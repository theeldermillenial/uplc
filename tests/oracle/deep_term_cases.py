"""Deep and wide UPLC programs for the CEK depth goldens.

Each case is a program whose depth (or width) would overflow Python's stack
in a recursive evaluator, compile pass, discharge or printer. The Haskell
``uplc evaluate`` (plutus 1.71.0.0) evaluates all of them; the goldens in
``tests/golden/deep_terms.golden.json`` are its results, recorded by
``tests/oracle/record_deep_terms.py``.

The programs are built without recursion. Depths go up to 200,000, the
nesting the flat decoder is tested to. Programs whose *result* is deep stop at
5,000 (still five times Python's default recursion limit): Haskell's pretty
printer indents each level, so printing a result ``n`` deep takes O(n^2)
characters, and the golden needs the printed result.
"""

from __future__ import annotations

from typing import Callable, Dict

from uplc.ast import (
    AST,
    Apply,
    BuiltIn,
    BuiltInFun,
    BuiltinBool,
    BuiltinInteger,
    BuiltinUnit,
    Case,
    Constr,
    Delay,
    Error,
    Force,
    Lambda,
    Program,
    Variable,
)

VERSION = (1, 1, 0)


def force_delay(n: int, inner: AST = None) -> Program:
    """``(force (delay ... (con unit ()) ...))``, ``n`` pairs deep (the S5 reproducer)."""
    t = BuiltinUnit() if inner is None else inner
    for _ in range(n):
        t = Force(Delay(t))
    return Program(VERSION, t)


def apply_lambda(n: int) -> Program:
    """``[(lam x1 [(lam x2 ... x1 ...) (con integer 2)]) (con integer 1)]``.

    ``n`` nested let-bindings; the innermost body looks up the outermost
    variable, at de Bruijn index ``n``.
    """
    t: AST = Variable("x1")
    for k in range(n, 0, -1):
        t = Apply(Lambda(f"x{k}", t), BuiltinInteger(k))
    return Program(VERSION, t)


def lambda_chain(n: int) -> Program:
    """``(lam x1 (lam x2 ... (lam xn x1)))``: a deep result to discharge and print."""
    t: AST = Variable("x1")
    for k in range(n, 0, -1):
        t = Lambda(f"x{k}", t)
    return Program(VERSION, t)


def delay_closure(n: int) -> Program:
    """``[(lam y (delay ... (delay y))) (con integer 7)]``: discharge substitutes ``y`` at depth ``n``."""
    t: AST = Variable("y")
    for _ in range(n):
        t = Delay(t)
    return Program(VERSION, Apply(Lambda("y", t), BuiltinInteger(7)))


def constr_wide(n: int) -> Program:
    """``(constr 0 (con integer 0) ... (con integer n-1))``."""
    return Program(VERSION, Constr(0, [BuiltinInteger(i) for i in range(n)]))


def constr_nested(n: int) -> Program:
    """``(constr 0 (constr 0 ... (con integer 0)))``, ``n`` deep."""
    t: AST = BuiltinInteger(0)
    for _ in range(n):
        t = Constr(0, [t])
    return Program(VERSION, t)


def case_nested(n: int) -> Program:
    """``(case (constr 0 (case (constr 0 ...) (lam x x))) (lam x x))``, ``n`` deep."""
    t: AST = BuiltinInteger(42)
    for _ in range(n):
        t = Case(Constr(0, [t]), [Lambda("x", Variable("x"))])
    return Program(VERSION, t)


def add_chain(n: int) -> Program:
    """``[(builtin addInteger) (con integer 1) [... (con integer 0)]]``, ``n`` deep."""
    t: AST = BuiltinInteger(0)
    for _ in range(n):
        t = Apply(Apply(BuiltIn(BuiltInFun.AddInteger), BuiltinInteger(1)), t)
    return Program(VERSION, t)


def partial_builtin_deep_arg(n: int) -> Program:
    """``[(force (builtin ifThenElse)) (con bool True) <lambda chain n>]``: a partial builtin result."""
    return Program(
        VERSION,
        Apply(
            Apply(Force(BuiltIn(BuiltInFun.IfThenElse)), BuiltinBool(True)),
            lambda_chain(n).term,
        ),
    )


def force_non_delay(n: int) -> Program:
    """``(force (delay ... (force (con unit ())) ...))``: a structural failure at depth ``n``."""
    return force_delay(n, Force(BuiltinUnit()))


def error_deep(n: int) -> Program:
    """``(force (delay ... (error) ...))``: ``error`` at depth ``n``."""
    return force_delay(n, Error())


def apply_lambda_error(n: int) -> Program:
    """:func:`apply_lambda` with an ``error`` innermost: fails with ``n`` frames and bindings live."""
    t: AST = Error()
    for k in range(n, 0, -1):
        t = Apply(Lambda(f"x{k}", t), BuiltinInteger(k))
    return Program(VERSION, t)


CASES: Dict[str, Callable[[], Program]] = {
    "force_delay_2000": lambda: force_delay(2000),
    "force_delay_20000": lambda: force_delay(20000),
    "force_delay_200000": lambda: force_delay(200000),
    "apply_lambda_2000": lambda: apply_lambda(2000),
    "apply_lambda_20000": lambda: apply_lambda(20000),
    "apply_lambda_100000": lambda: apply_lambda(100000),
    "lambda_chain_5000": lambda: lambda_chain(5000),
    "delay_closure_5000": lambda: delay_closure(5000),
    "constr_wide_100000": lambda: constr_wide(100000),
    "constr_nested_5000": lambda: constr_nested(5000),
    "case_nested_50000": lambda: case_nested(50000),
    "add_chain_100000": lambda: add_chain(100000),
    "partial_builtin_deep_arg_5000": lambda: partial_builtin_deep_arg(5000),
    "force_non_delay_20000": lambda: force_non_delay(20000),
    "error_deep_200000": lambda: error_deep(200000),
    "apply_lambda_error_100000": lambda: apply_lambda_error(100000),
}

#: Restricting-mode cases: (case, cpu, mem) for ``uplc evaluate -R cpu:mem``.
#: The limits are below what the program needs, so it runs out of budget
#: deep inside the term.
RESTRICTING: Dict[str, tuple] = {
    "force_delay_200000": (1_000_000_000, 14_000_000),
    "apply_lambda_100000": (10_000_000_000, 1_000_000),
}
