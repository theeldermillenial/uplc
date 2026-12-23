"""Typed CEK errors and deep terms, against the Haskell ``uplc`` (plutus 1.71.0.0).

* ``corpus_error_classes.golden.json``: for every conformance case that fails
  to evaluate, the Haskell error (``MachineError`` / ``CekUserError``) and the
  budget spent until it. uplc must fail with the same
  :mod:`uplc.evaluation_exception` class and spend the same budget
  (``tests/oracle/record_error_classes.py``).
* ``deep_terms.golden.json``: programs nested up to 200,000 deep
  (``tests/oracle/deep_term_cases.py``). Haskell evaluates them; uplc must
  give the same result (compared as flat, so up to alpha-equivalence), the
  same budget, and in restricting mode the same out-of-budget point
  (``tests/oracle/record_deep_terms.py``).
* ``unlifting_order.golden.json``: builtin applications whose arguments fail
  to unlift (``tests/oracle/unlifting_order_cases.py``). Arguments unlift left
  to right before the builtin is costed, so the first failing argument decides
  the class (structural type mismatch or operational bound) and the budget;
  the shape of a ``SomeConstant`` argument is checked after costing
  (``tests/oracle/record_unlifting_order.py``).
* PLU-13: only a ``CekEvaluationException`` is an evaluation failure; a
  Python error inside the machine propagates out of ``Machine.eval``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import cbor2
import pytest

from uplc import evaluation_exception as ee
from uplc import ralist
from uplc.ast import (
    Apply,
    BuiltIn,
    BuiltInFun,
    BuiltinInteger,
    BuiltinUnit,
    Program,
)
from uplc.cost_model import (
    Budget,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
)
from uplc.flat_encoder import encode_program
from uplc.machine import DEFAULT_SLIPPAGE, Machine
from uplc.semantics import NEWEST_SEMANTICS_VARIANT
from uplc.tools import parse, unflatten

TESTS = Path(__file__).parent
sys.path.insert(0, str(TESTS / "oracle"))
import deep_term_cases  # noqa: E402
import unlifting_order_cases  # noqa: E402

CORPUS = TESTS / "conformance" / "plutus-1.71.0.0" / "evaluation"
ERROR_GOLDEN = json.loads(
    (TESTS / "golden" / "corpus_error_classes.golden.json").read_text()
)["cases"]
DEEP_GOLDEN = json.loads((TESTS / "golden" / "deep_terms.golden.json").read_text())[
    "cases"
]
UNLIFTING_GOLDEN = json.loads(
    (TESTS / "golden" / "unlifting_order.golden.json").read_text()
)["cases"]
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)


def _machine(budget: Budget = UNLIMITED) -> Machine:
    """``uplc evaluate`` (and the conformance runner): cost models E, variant G."""
    return Machine(
        budget,
        default_cek_machine_cost_model_for_testing(),
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def test_haskell_slippage():
    assert DEFAULT_SLIPPAGE == 200


@pytest.mark.parametrize("case", sorted(ERROR_GOLDEN), ids=str)
def test_corpus_failure_class_and_budget(case: str):
    expected = ERROR_GOLDEN[case]
    name = case.rsplit("/", 1)[-1]
    program = parse((CORPUS / case / f"{name}.uplc").read_text())
    r = _machine().eval(program)
    assert isinstance(r.result, ee.CekEvaluationException), r.result
    assert type(r.result).__name__ == expected["error"]
    assert r.result.is_structural == issubclass(
        getattr(ee, expected["error"]), ee.StructuralError
    )
    assert (r.cost.cpu, r.cost.memory) == (expected["cpu"], expected["mem"])


@pytest.mark.parametrize("case", sorted(UNLIFTING_GOLDEN), ids=str)
def test_unlifting_order(case: str):
    expected = UNLIFTING_GOLDEN[case]
    program = parse(expected["program"])
    r = _machine().eval(program)
    exp = expected["counting"]
    assert type(r.result).__name__ == exp["error"], r.result
    assert (r.cost.cpu, r.cost.memory) == (exp["cpu"], exp["mem"])
    if "restricting" in expected:
        rexp = expected["restricting"]
        rr = _machine(Budget(rexp["cpu_limit"], rexp["mem_limit"])).eval(program)
        assert type(rr.result).__name__ == rexp["error"], rr.result
        if "remaining" in rexp:
            remaining = rr.result.remaining
            assert [remaining.cpu, remaining.memory] == rexp["remaining"]


@pytest.mark.parametrize("case", sorted(unlifting_order_cases.HUGE_INT_CASES), ids=str)
def test_failure_independent_of_int_digit_limit(case: str):
    """A host that lowers ``sys.set_int_max_str_digits`` does not change a verdict."""
    expected = UNLIFTING_GOLDEN[case]["counting"]
    program = parse(UNLIFTING_GOLDEN[case]["program"])
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    try:
        r = _machine().eval(program)
        str(r.result)
    finally:
        sys.set_int_max_str_digits(old)
    assert type(r.result).__name__ == expected["error"], r.result
    assert (r.cost.cpu, r.cost.memory) == (expected["cpu"], expected["mem"])


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.mark.parametrize("case", sorted(DEEP_GOLDEN), ids=str)
def test_deep_term(case: str):
    expected = DEEP_GOLDEN[case]
    flat = encode_program(deep_term_cases.CASES[case]())
    assert _sha(flat) == expected["program_sha256"]
    # Through the flat decoder, as a script reaches the machine.
    program = unflatten(cbor2.dumps(flat), strict=True)
    r = _machine().eval(program)
    exp = expected["counting"]
    if exp["kind"] == "ok":
        assert not r.failed, r.result
        result = encode_program(Program(program.version, r.result))
        assert _sha(result) == exp["result_flat_sha256"]
        # Printing the result must not recurse either.
        assert r.result.dumps()
    else:
        assert type(r.result).__name__ == exp["error"]
        # The cause is discharged on demand, also without recursion.
        r.result.cause
    assert (r.cost.cpu, r.cost.memory) == (exp["cpu"], exp["mem"])
    if "restricting" in expected:
        rexp = expected["restricting"]
        rr = _machine(Budget(rexp["cpu_limit"], rexp["mem_limit"])).eval(program)
        assert type(rr.result).__name__ == rexp["error"]
        remaining = rr.result.remaining
        assert [remaining.cpu, remaining.memory] == rexp["remaining"]


# --- PLU-13: only CekEvaluationException is a script failure -------------------------


def test_internal_error_propagates(monkeypatch):
    """A Python error in a builtin denotation is a bug, not a script failure."""
    from uplc import ast as uplc_ast

    def broken(x, y):
        raise TypeError("a bug")

    broken.arg_types = (BuiltinInteger, BuiltinInteger)
    monkeypatch.setitem(uplc_ast.BuiltInFunEvalMap, BuiltInFun.AddInteger, broken)
    program = Program(
        (1, 1, 0),
        Apply(
            Apply(BuiltIn(BuiltInFun.AddInteger), BuiltinInteger(1)), BuiltinInteger(2)
        ),
    )
    with pytest.raises(TypeError, match="a bug"):
        _machine().eval(program)


def test_builtin_failure_is_operational():
    program = parse(
        "(program 1.1.0 [(builtin divideInteger) (con integer 1) (con integer 0)])"
    )
    r = _machine().eval(program)
    assert isinstance(r.result, ee.CekEvaluationFailure)
    assert r.result.is_operational
    # The cause is the failing application, discharged on demand.
    assert r.result.cause.dumps() == (
        "[[(builtin divideInteger) (con integer 1)] (con integer 0)]"
    )


def test_out_of_budget_is_operational():
    r = _machine(Budget(100, 100)).eval(Program((1, 1, 0), BuiltinUnit()))
    assert isinstance(r.result, ee.CekOutOfExError)
    assert r.result.is_operational
    assert r.result.remaining.cpu < 0 or r.result.remaining.memory < 0


def test_free_variable_is_a_scope_error():
    """``checkScope`` / ``deBruijnTerm``: a free variable fails before evaluation."""
    from uplc.transformer.unique_variables import FreeVariableError

    r = _machine().eval(parse("(program 1.1.0 (lam x (delay y)))"))
    assert isinstance(r.result, FreeVariableError)
    assert (r.cost.cpu, r.cost.memory) == (0, 0)


def test_errors_pickle():
    import pickle

    e = ee.MissingCaseBranchMachineError(3, object())
    e2 = pickle.loads(pickle.dumps(e))
    assert type(e2) is ee.MissingCaseBranchMachineError
    assert e2.index == 3 and str(e2) == str(e) and e2.cause is None


# --- the environment (Data.RandomAccessList.SkewBinary) --------------------------------


def test_ralist_index_and_cons():
    env = ralist.EMPTY
    for i in range(1, 1001):
        env = ralist.cons(i, env)
    assert ralist.length(env) == 1000
    # index 1 is the last cons
    assert ralist.to_list(env) == list(range(1000, 0, -1))
    assert ralist.index_one(env, 0) is ralist.MISSING
    assert ralist.index_one(env, 1001) is ralist.MISSING
