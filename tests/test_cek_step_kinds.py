"""Each machine step is charged to its own ``StepKind``.

In plutus 1.71 every ``cek*Cost`` of every machine cost model (A to E) is the
same for all nine step kinds, so a step charged to the wrong kind does not
change any budget the conformance corpus or the gate goldens check. The ledger
takes the step costs from the on-chain cost model parameters
(``cekVarCost-exBudgetCPU`` and the rest), which can differ per kind, so the
machine must still charge each step to its own kind.

These tests give each kind its own cost and check the per-kind step counts of
small programs that go through every fused path of :meth:`Machine._run`. The
expected counts are worked out by hand from the rules of ``computeCek``
(``UntypedPlutusCore.Evaluation.Machine.Cek.Internal``, plutus 1.71.0.0,
Internal.hs:827-875): each ``computeCek`` call on a term counts one step of
that term's kind (``stepAndMaybeSpend``), ``error`` counts none, and a
``returnCek`` counts none.
"""

from __future__ import annotations

import pytest

from uplc.cost_model import (
    Budget,
    CekMachineCostModel,
    CekOp,
    ConstantCost,
    default_builtin_cost_model_for_testing,
)
from uplc.machine import Machine
from uplc.semantics import NEWEST_SEMANTICS_VARIANT
from uplc.tools import parse

UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)

#: Kinds in ``StepKind`` order; kind ``i`` costs ``BASE ** i`` CPU, so the
#: CPU spent on steps spells out the count of every kind in base ``BASE``
#: (``BASE ** 8`` stays well below the ``SatInt`` bound).
KINDS = (
    CekOp.Const,
    CekOp.Var,
    CekOp.Lam,
    CekOp.Apply,
    CekOp.Delay,
    CekOp.Force,
    CekOp.Builtin,
    CekOp.Constr,
    CekOp.Case,
)
BASE = 100


def _cek_model(step_cpu) -> CekMachineCostModel:
    cpu = {op: ConstantCost(step_cpu(i)) for i, op in enumerate(KINDS)}
    cpu[CekOp.Startup] = ConstantCost(0)
    memory = {op: ConstantCost(0) for op in (*KINDS, CekOp.Startup)}
    return CekMachineCostModel(cpu=cpu, memory=memory)


def _cpu(program, model: CekMachineCostModel) -> int:
    result = Machine(
        UNLIMITED,
        model,
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    ).eval(program)
    assert not result.failed, result.result
    return result.cost.cpu


def step_counts(source: str) -> dict:
    """The number of steps of each kind the machine charges for ``source``."""
    program = parse(source)
    # The builtin costs do not depend on the step costs: take them out.
    steps = _cpu(program, _cek_model(lambda i: BASE**i)) - _cpu(
        program, _cek_model(lambda i: 0)
    )
    counts = {}
    for op in KINDS:
        steps, n = divmod(steps, BASE)
        if n:
            counts[op.name] = n
    assert steps == 0
    assert all(n < BASE for n in counts.values())
    return counts


CASES = {
    # Apply; the lambda returns to FrameAwaitFunTerm with a constant argument
    # (the fused lambda path); the body's variable.
    "lam-const-arg": (
        "(program 1.1.0 [(lam x x) (con integer 7)])",
        {"Apply": 1, "Lam": 1, "Const": 1, "Var": 1},
    ),
    # The argument is a lambda (computed, awaiting the lambda); in the body the
    # function comes back from a variable and takes a constant argument (the
    # fused return path).
    "var-fun-const-arg": (
        "(program 1.1.0 [(lam f [f (con integer 1)]) (lam x x)])",
        {"Apply": 2, "Lam": 2, "Var": 2, "Const": 1},
    ),
    # The fused return path with a variable argument, and a variable at de
    # Bruijn index 2.
    "var-fun-var-arg": (
        "(program 1.1.0 [[(lam f (lam y [f y])) (lam x x)] (con integer 3)])",
        {"Apply": 3, "Lam": 3, "Const": 1, "Var": 3},
    ),
    # A delay returned to FrameForce (the fused force path).
    "force-delay": (
        "(program 1.1.0 [(force (delay (lam x x))) (con unit ())])",
        {"Apply": 1, "Force": 1, "Delay": 1, "Lam": 1, "Const": 1, "Var": 1},
    ),
    # A forced builtin, partially applied and then saturated, with variable
    # arguments (the inlined builtin force and application).
    "builtin-var-args": (
        "(program 1.1.0 [(lam a [[(force (builtin ifThenElse)) (con bool True)] a a])"
        " (con integer 5)])",
        {"Apply": 4, "Lam": 1, "Const": 2, "Force": 1, "Builtin": 1, "Var": 2},
    ),
    # constr and case: the branch takes the constructor's field.
    "case-constr": (
        "(program 1.1.0 (case (constr 0 (con integer 1))"
        " (lam a [[(builtin addInteger) a] a])))",
        {
            "Case": 1,
            "Constr": 1,
            "Const": 1,
            "Lam": 1,
            "Apply": 2,
            "Builtin": 1,
            "Var": 2,
        },
    ),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_step_kinds(name: str):
    source, expected = CASES[name]
    assert step_counts(source) == expected
