"""The budgets of vibe-node's CEK timing gate, against the Haskell ``uplc`` (plutus 1.71.0.0).

vibe-node's m7.5.6 gate times six scripts that spend a whole transaction's
budget at the devnet's ``maxTxExUnits`` (10,000,000,000 steps, 140,000,000
memory). ``cek_timing_gate_m7.5.6.golden.json`` is that run's golden
(``tests/oracle/cek_timing_gate_cases.py``): for each workload the largest
iteration count ``n`` whose Haskell budget fits, and Haskell's results at
``n`` and ``n + 1``.

The CEK machine was made faster for the gate (vibe-node m7.5.12) without
changing what it computes or spends; this test holds it to the golden at
exactly the budgets the gate runs at:

* counting mode: the result and the exact budget;
* restricting mode at the devnet budget: ``n`` succeeds with exactly Haskell's
  budget left over, ``n + 1`` runs out (``CekOutOfExError``) with exactly
  Haskell's remaining budget, which depends on the order the accumulated step
  costs and the builtin costs are spent in and on the slippage (200 steps,
  Note [Cost slippage] of ``UntypedPlutusCore.Evaluation.Machine.Cek.Internal``);
* the ledger path the gate times (``deserialiseScript``, then
  ``evaluateScriptRestricting`` with the context argument ``I 0``) at
  protocol versions 10 and 11: ``n`` spends Haskell's budget, ``n + 1`` fails.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from uplc import evaluation_exception as ee
from uplc.ast import PlutusInteger, Program
from uplc.cost_model import (
    Budget,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
    default_cost_model_params_for_variant,
)
from uplc.flat_encoder import encode_program
from uplc.ledger_api.eval import (
    CekError,
    VerboseMode,
    evaluate_script_restricting,
)
from uplc.ledger_api.evaluation_context import mk_evaluation_context
from uplc.ledger_api.param_name import param_names
from uplc.ledger_api.serialised_script import deserialise_script
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL
from uplc.machine import Machine
from uplc.semantics import NEWEST_SEMANTICS_VARIANT, BuiltinSemanticsVariant as V
from uplc.tools import flatten

TESTS = Path(__file__).parent
sys.path.insert(0, str(TESTS / "oracle"))
import cek_timing_gate_cases as cases  # noqa: E402

GOLDEN_PATH = TESTS / "golden" / "cek_timing_gate_m7.5.6.golden.json"
#: The SHA-256 of vibe-node's infra/devnet/results/m7.5.6/golden.json.
GOLDEN_SHA256 = "289af343f4dc4e935af91404686c6a234a693aaa25100905149a1b1e2d4d1a0a"
GOLDEN = json.loads(GOLDEN_PATH.read_text())
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)


def _machine(budget: Budget) -> Machine:
    """``uplc evaluate``: cost model E, variant G (the recording's parameters)."""
    return Machine(
        budget,
        default_cek_machine_cost_model_for_testing(),
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def test_golden_is_the_gate_run():
    assert hashlib.sha256(GOLDEN_PATH.read_bytes()).hexdigest() == GOLDEN_SHA256
    assert tuple(GOLDEN["tx_budget"]) == cases.GATE_BUDGET
    assert set(GOLDEN["workloads"]) == set(cases.WORKLOADS)


CASES = [(w, tag) for w in sorted(cases.WORKLOADS) for tag in ("fit", "over")]


@pytest.mark.parametrize("workload,tag", CASES, ids=[f"{w}-{t}" for w, t in CASES])
def test_gate_budget(workload: str, tag: str):
    entry = GOLDEN["workloads"][workload]
    n = entry["n"] + (tag == "over")
    expected = entry[tag]
    program = cases.program(workload, n)
    assert (
        hashlib.sha256(encode_program(program)).hexdigest()
        == expected["program_sha256"]
    )

    counting = _machine(UNLIMITED).eval(program)
    exp = expected["counting"]
    assert exp["kind"] == "ok"
    assert not counting.failed, counting.result
    result = encode_program(Program(program.version, counting.result))
    assert hashlib.sha256(result).hexdigest() == exp["result_flat_sha256"]
    assert (counting.cost.cpu, counting.cost.memory) == (exp["cpu"], exp["mem"])

    rexp = expected["restricting"]
    limit = Budget(rexp["cpu_limit"], rexp["mem_limit"])
    assert (limit.cpu, limit.memory) == cases.GATE_BUDGET
    restricted = _machine(limit).eval(program)
    if rexp["kind"] == "ok":
        assert not restricted.failed, restricted.result
        spent = restricted.cost
        assert [limit.cpu - spent.cpu, limit.memory - spent.memory] == rexp["remaining"]
    else:
        assert type(restricted.result) is ee.CekOutOfExError, restricted.result
        assert rexp["error"] == "CekOutOfExError"
        remaining = restricted.result.remaining
        assert [remaining.cpu, remaining.memory] == rexp["remaining"]


def _ledger_context():
    defaults = default_cost_model_params_for_variant(V.E)
    ctx, _ = mk_evaluation_context(
        LL.PlutusV3, [defaults[name] for name in param_names(LL.PlutusV3)]
    )
    return ctx


LEDGER_CASES = [(w, pv) for w in sorted(cases.WORKLOADS) for pv in (10, 11)]


@pytest.mark.parametrize(
    "workload,pv", LEDGER_CASES, ids=[f"{w}-pv{pv}" for w, pv in LEDGER_CASES]
)
def test_gate_ledger_path(workload: str, pv: int):
    """What the gate checks before it times: Haskell's budget at ``n``, a failure at ``n + 1``."""
    entry = GOLDEN["workloads"][workload]
    ctx = _ledger_context()
    budget = Budget(*cases.GATE_BUDGET)

    def run(n: int):
        program = cases.program(workload, n)
        # The script without its context argument: the ledger applies it.
        binary = flatten(type(program)(program.version, program.term.f))
        script = deserialise_script(LL.PlutusV3, pv, binary)
        _, result = evaluate_script_restricting(
            LL.PlutusV3, pv, VerboseMode.Quiet, ctx, budget, script, [PlutusInteger(0)]
        )
        return result

    spent = run(entry["n"])
    want = entry["fit"]["counting"]
    assert isinstance(spent, Budget), spent
    assert (spent.cpu, spent.memory) == (want["cpu"], want["mem"])
    over = run(entry["n"] + 1)
    assert isinstance(over, CekError), over
    assert type(over.exception) is ee.CekOutOfExError, over
    remaining = over.exception.remaining
    assert [remaining.cpu, remaining.memory] == entry["over"]["restricting"][
        "remaining"
    ]
