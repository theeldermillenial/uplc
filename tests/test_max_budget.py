"""Whole-transaction budgets, against the Haskell ``uplc`` (plutus 1.71.0.0).

``max_budget.golden.json`` holds, for each workload of
``tests/oracle/max_budget_cases.py``, the largest iteration count ``n`` whose
budget fits a whole transaction's ex-units (10,000,000,000 CPU, 14,000,000
memory), as Haskell counts it, and Haskell's results at ``n`` and ``n + 1``
(``tests/oracle/record_max_budget.py``):

* counting mode: the result and the exact budget;
* restricting mode at the transaction budget: ``n`` succeeds with exactly
  Haskell's budget left over, ``n + 1`` runs out (``CekOutOfExError``) at
  exactly Haskell's point, which depends on the slippage (200 steps,
  Note [Cost slippage] of ``UntypedPlutusCore.Evaluation.Machine.Cek.Internal``).

These are the scripts ``benchmarks/cek_max_budget.py`` times. The CPU budget
of ``loop`` at ``n + 1`` is not exhausted: it runs out of memory first.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from uplc import evaluation_exception as ee
from uplc.ast import Program
from uplc.cost_model import (
    Budget,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
)
from uplc.flat_encoder import encode_program
from uplc.machine import Machine
from uplc.semantics import NEWEST_SEMANTICS_VARIANT

TESTS = Path(__file__).parent
sys.path.insert(0, str(TESTS / "oracle"))
import max_budget_cases  # noqa: E402

GOLDEN = json.loads((TESTS / "golden" / "max_budget.golden.json").read_text())
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)


def _machine(budget: Budget) -> Machine:
    """``uplc evaluate``: cost model E, variant G (the recording's parameters)."""
    return Machine(
        budget,
        default_cek_machine_cost_model_for_testing(),
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def test_golden_budget_is_the_cases_budget():
    assert tuple(GOLDEN["tx_budget"]) == max_budget_cases.TX_BUDGET
    assert set(GOLDEN["workloads"]) == set(max_budget_cases.WORKLOADS)


CASES = [
    (w, tag) for w in sorted(max_budget_cases.WORKLOADS) for tag in ("fit", "over")
]


@pytest.mark.parametrize("workload,tag", CASES, ids=[f"{w}-{t}" for w, t in CASES])
def test_max_budget(workload: str, tag: str):
    entry = GOLDEN["workloads"][workload]
    n = entry["n"] + (tag == "over")
    expected = entry[tag]
    program = max_budget_cases.program(workload, n)
    flat = encode_program(program)
    assert hashlib.sha256(flat).hexdigest() == expected["program_sha256"]

    counting = _machine(UNLIMITED).eval(program)
    exp = expected["counting"]
    assert exp["kind"] == "ok"
    assert not counting.failed, counting.result
    result = encode_program(Program(program.version, counting.result))
    assert hashlib.sha256(result).hexdigest() == exp["result_flat_sha256"]
    assert (counting.cost.cpu, counting.cost.memory) == (exp["cpu"], exp["mem"])

    rexp = expected["restricting"]
    limit = Budget(rexp["cpu_limit"], rexp["mem_limit"])
    restricted = _machine(limit).eval(program)
    if rexp["kind"] == "ok":
        assert not restricted.failed, restricted.result
        spent = restricted.cost
        assert [limit.cpu - spent.cpu, limit.memory - spent.memory] == rexp["remaining"]
    else:
        assert isinstance(restricted.result, ee.CekOutOfExError), restricted.result
        remaining = restricted.result.remaining
        assert [remaining.cpu, remaining.memory] == rexp["remaining"]
