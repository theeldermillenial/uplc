"""Time the CEK machine on scripts that spend a whole transaction's budget.

vibe-node's timing gate (m7.5.6): Haskell cardano-node 11.2.4 drops a
transaction whose validation takes longer than the 1 s mempool soft timeout,
so a worst-case transaction must validate (phase 1 and phase 2) in at most
250 ms p99. This benchmark times only the script evaluation, on the
workloads of ``tests/oracle/max_budget_cases.py`` at the iteration count that
fits the transaction budget, as recorded from the Haskell ``uplc`` in
``tests/golden/max_budget.golden.json``. Each run evaluates in restricting
mode at the transaction budget, as the ledger does, with cost model E and
variant G (the costs of PlutusV3 at protocol version 11 and later); it first
checks that the budget left over equals Haskell's
(``tests/test_max_budget.py`` checks the rest).

Usage::

    python benchmarks/cek_max_budget.py [--reps 20] [--workloads loop ...]

It prints a Markdown table: median, p99 (nearest rank) and maximum wall time
per evaluation, and whether the maximum is within the 250 ms gate. The
authoritative numbers are those measured on the machine the node runs on.
Not run in CI.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "oracle"))
import max_budget_cases  # noqa: E402

from uplc.cost_model import (  # noqa: E402
    Budget,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
)
from uplc.machine import Machine  # noqa: E402
from uplc.semantics import NEWEST_SEMANTICS_VARIANT  # noqa: E402

GOLDEN = json.loads((ROOT / "tests" / "golden" / "max_budget.golden.json").read_text())
GATE_MS = 250.0


def _p99(times: list) -> float:
    ordered = sorted(times)
    return ordered[max(0, math.ceil(0.99 * len(ordered)) - 1)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reps", type=int, default=20)
    ap.add_argument("--workloads", nargs="*", default=list(max_budget_cases.WORKLOADS))
    args = ap.parse_args()

    cpu, mem = GOLDEN["tx_budget"]
    limit = Budget(cpu, mem)
    cek = default_cek_machine_cost_model_for_testing()
    builtins = default_builtin_cost_model_for_testing()
    print(f"# CEK max-budget benchmark: budget cpu={cpu:,} mem={mem:,}")
    print(
        f"python {platform.python_version()} ({platform.python_implementation()}) "
        f"on {platform.machine()}; {args.reps} reps\n"
    )
    print(
        "| workload | iterations | cpu (Haskell) | mem (Haskell) | budget matches "
        "| median ms | p99 ms | max ms | gate |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    for name in args.workloads:
        entry = GOLDEN["workloads"][name]
        n = entry["n"]
        exp = entry["fit"]
        program = max_budget_cases.program(name, n)
        times, result = [], None
        for _ in range(args.reps):
            machine = Machine(
                limit, cek, builtins, semantics_variant=NEWEST_SEMANTICS_VARIANT
            )
            t0 = time.perf_counter()
            result = machine.eval(program)
            times.append((time.perf_counter() - t0) * 1000)
        left = [cpu - result.cost.cpu, mem - result.cost.memory]
        matches = not result.failed and left == exp["restricting"]["remaining"]
        worst = max(times)
        print(
            f"| {name} | {n:,} | {exp['counting']['cpu']:,} | {exp['counting']['mem']:,} "
            f"| {'yes' if matches else 'NO'} | {statistics.median(times):,.0f} "
            f"| {_p99(times):,.0f} | {worst:,.0f} "
            f"| {'pass' if worst <= GATE_MS else 'FAIL'} |",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
