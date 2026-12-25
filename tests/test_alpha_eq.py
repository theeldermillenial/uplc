"""``uplc.alpha_eq``: the ``==`` of ``Term Name`` (``eqTermM``, plutus-core 1.71.0.0).

The conformance tiers in ``test_plutus_conformance.py`` compare every result
and every flat decode with Haskell's expected program by :func:`eq_program`,
so they cover the positive side on Haskell's own output. These cases pin the
rules of ``eqTermM`` (UntypedPlutusCore/Core/Instance/Eq.hs) and ``eqNameM``
(PlutusCore/Eq.hs) that decide a negative.
"""

from __future__ import annotations

import pytest

from uplc.alpha_eq import eq_program, eq_term
from uplc.ast import (
    BuiltIn,
    BuiltInFun,
    BuiltinInteger,
    Constr,
    ForcedBuiltIn,
    Lambda,
    Variable,
)
from uplc.tools import eval as uplc_eval
from uplc.tools import parse

SAME = [
    # withTwinBindings: binders may differ.
    ("(lam x x)", "(lam y y)"),
    ("(lam x (lam y [x y]))", "(lam a (lam b [a b]))"),
    # Shadowing: the innermost binder wins on both sides.
    ("(lam x (lam x x))", "(lam a (lam b b))"),
    ("(constr 0 (lam x x) (lam y y))", "(constr 0 (lam a a) (lam a a))"),
    ("(case (con integer 1) (lam x x))", "(case (con integer 1) (lam y y))"),
    ("(con (list integer) [1, 2])", "(con (list integer) [1,2])"),
]

DIFFERENT = [
    # A bound variable maps to its twin binder only.
    ("(lam x (lam y x))", "(lam x (lam y y))"),
    # eqNameM: a bound variable never equals a free one.
    ("(lam x x)", "(lam x y)"),
    # Constants compare by type and value (eqM con1 con2).
    ("(con integer 1)", "(con integer 2)"),
    ("(con integer 1)", "(con data (I 1))"),
    ("(con (list integer) [])", "(con (list bool) [])"),
    ("(con data (Map [(I 1, I 2)]))", "(con data (Map [(I 2, I 1)]))"),
    # zipExact: constr fields and case branches must have the same length.
    ("(constr 0 (con unit ()))", "(constr 0 (con unit ()) (con unit ()))"),
    ("(constr 0)", "(constr 1)"),
    ("(case (con unit ()) (con unit ()))", "(case (con unit ()))"),
    ("(builtin addInteger)", "(builtin subtractInteger)"),
    ("(delay (con unit ()))", "(force (con unit ()))"),
]


def _program(term: str):
    return parse(f"(program 1.1.0 {term})")


@pytest.mark.parametrize("a,b", SAME)
def test_alpha_equivalent(a, b):
    assert eq_program(_program(a), _program(b))
    assert eq_program(_program(b), _program(a))


@pytest.mark.parametrize("a,b", DIFFERENT)
def test_not_alpha_equivalent(a, b):
    assert not eq_program(_program(a), _program(b))
    assert not eq_program(_program(b), _program(a))


def test_free_variables_compare_by_name():
    assert eq_term(Variable("x"), Variable("x"))
    assert not eq_term(Variable("x"), Variable("y"))


def test_program_versions_must_match():
    assert not eq_program(
        parse("(program 1.0.0 (con unit ()))"), parse("(program 1.1.0 (con unit ()))")
    )


def test_forced_builtin_is_its_application_spine():
    # A partially applied builtin, as the machine's discharge returns it, is
    # the term [(force ... (builtin f)) a1 ... an] (dischargeCekValue).
    spine = parse("(program 1.0.0 [(force (builtin ifThenElse)) (con bool True)])").term
    value = ForcedBuiltIn(
        BuiltInFun.IfThenElse, 1, [parse("(program 1.0.0 (con bool True))").term]
    )
    assert eq_term(value, spine)
    assert not eq_term(
        ForcedBuiltIn(BuiltInFun.IfThenElse, 0, value.bound_arguments), spine
    )
    assert eq_term(
        BuiltIn(BuiltInFun.AddInteger),
        parse("(program 1.0.0 (builtin addInteger))").term,
    )


def test_evaluated_closure_is_discharged():
    # [(lam x (lam y x)) (con integer 1)] evaluates to (lam y (con integer 1)).
    program = parse("(program 1.0.0 [(lam x (lam y x)) (con integer 1)])")
    result = uplc_eval(program).result
    assert eq_term(result, parse("(program 1.0.0 (lam z (con integer 1)))").term)
    assert not eq_term(result, parse("(program 1.0.0 (lam z (con integer 2)))").term)


def test_deep_terms_compare():
    a = b = BuiltinInteger(0)
    for _ in range(100_000):
        a = Lambda("x", Constr(0, [a]))
        b = Lambda("y", Constr(0, [b]))
    assert eq_term(a, b)
