"""Time and profile uplc on the workloads of vibe-node's CEK timing gate.

vibe-node's m7.5.6 gate (``infra/devnet/scripts/cek_timing_gate.sh``) times
six whole-budget scripts through the node's phase-2 path, at the devnet's
``maxTxExUnits`` (10,000,000,000 steps, 140,000,000 memory) and at protocol
versions 10 and 11, and fails a workload whose p99 is over 250 ms. This
benchmark times the same path inside uplc, so the CEK machine can be measured
without the node: per repetition, ``deserialise_script`` of the flat script
(``deserialiseScript``), then ``evaluate_script_restricting``
(``evaluateScriptRestricting``) with the context argument ``I 0`` and the
PlutusV3 cost model E in ledger order. It first checks the budget against the
Haskell golden (``tests/golden/cek_timing_gate_m7.5.6.golden.json``).

Usage::

    python benchmarks/cek_timing_gate.py [--reps 100] [--pv 10 --pv 11]
        [--workloads loop add-integer unconstr-data] [--profile out.pstats]

``--profile`` runs one evaluation of each workload under cProfile instead and
prints the top functions by internal time. Not run in CI; the gate's own
numbers are those of the devnet host.
"""

from __future__ import annotations

import argparse
import cProfile
import json
import math
import platform
import pstats
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "oracle"))
import cek_timing_gate_cases as cases  # noqa: E402

from uplc.ast import PlutusInteger  # noqa: E402
from uplc.cost_model import Budget, default_cost_model_params_for_variant  # noqa: E402
from uplc.ledger_api.eval import VerboseMode, evaluate_script_restricting  # noqa: E402
from uplc.ledger_api.evaluation_context import mk_evaluation_context  # noqa: E402
from uplc.ledger_api.param_name import param_names  # noqa: E402
from uplc.ledger_api.serialised_script import deserialise_script  # noqa: E402
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL  # noqa: E402
from uplc.semantics import BuiltinSemanticsVariant as V  # noqa: E402
from uplc.tools import flatten  # noqa: E402

GOLDEN = json.loads(
    (ROOT / "tests" / "golden" / "cek_timing_gate_m7.5.6.golden.json").read_text()
)
GATE_MS = 250.0


def _p99(times: list) -> float:
    ordered = sorted(times)
    return ordered[max(0, math.ceil(0.99 * len(ordered)) - 1)]


def context():
    defaults = default_cost_model_params_for_variant(V.E)
    ctx, _ = mk_evaluation_context(
        LL.PlutusV3, [defaults[n] for n in param_names(LL.PlutusV3)]
    )
    return ctx


def script_bytes(workload: str, n: int) -> bytes:
    """The script without its context argument (the ledger applies it)."""
    program = cases.program(workload, n)
    return flatten(type(program)(program.version, program.term.f))


def runner(ctx, budget: Budget):
    args = [PlutusInteger(0)]

    def run(pv: int, binary: bytes):
        script = deserialise_script(LL.PlutusV3, pv, binary)
        _, result = evaluate_script_restricting(
            LL.PlutusV3, pv, VerboseMode.Quiet, ctx, budget, script, args
        )
        return result

    return run


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reps", type=int, default=100)
    ap.add_argument("--pv", type=int, action="append")
    ap.add_argument("--workloads", nargs="*", default=list(cases.FAILING))
    ap.add_argument("--profile", type=Path)
    args = ap.parse_args()
    pvs = args.pv or [10, 11]
    cpu, mem = GOLDEN["tx_budget"]
    run = runner(context(), Budget(cpu, mem))

    if args.profile:
        prof = cProfile.Profile()
        for name in args.workloads:
            binary = script_bytes(name, GOLDEN["workloads"][name]["n"])
            run(pvs[-1], binary)
            prof.enable()
            run(pvs[-1], binary)
            prof.disable()
        prof.dump_stats(str(args.profile))
        pstats.Stats(prof).sort_stats("tottime").print_stats(25)
        return 0

    print(
        f"python {platform.python_version()} ({platform.python_implementation()}) "
        f"on {platform.machine()}; {args.reps} reps after 1 warm-up; "
        f"budget cpu={cpu:,} mem={mem:,}\n"
    )
    print(
        "| workload | PV | n | budget matches Haskell | median ms | p99 ms | max ms | gate |"
    )
    print("|---|---|---|---|---|---|---|---|")
    code = 0
    for name in args.workloads:
        entry = GOLDEN["workloads"][name]
        want = entry["fit"]["counting"]
        binary = script_bytes(name, entry["n"])
        for pv in pvs:
            spent = run(pv, binary)
            times = []
            for _ in range(args.reps):
                t0 = time.perf_counter()
                spent = run(pv, binary)
                times.append((time.perf_counter() - t0) * 1000)
            matches = isinstance(spent, Budget) and (spent.cpu, spent.memory) == (
                want["cpu"],
                want["mem"],
            )
            code |= not matches
            p99 = _p99(times)
            print(
                f"| {name} | {pv} | {entry['n']:,} | {'yes' if matches else 'NO'} "
                f"| {statistics.median(times):,.1f} | {p99:,.1f} | {max(times):,.1f} "
                f"| {'pass' if p99 <= GATE_MS else 'FAIL'} |",
                flush=True,
            )
    return code


if __name__ == "__main__":
    sys.exit(main())
