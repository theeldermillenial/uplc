"""``show`` of CEK evaluation errors against the Haskell ``uplc`` (plutus 1.71.0.0).

The golden ``tests/golden/cek_error_show_1.71.0.0.golden.json`` was recorded
with ``tests/oracle/record_cek_error_show.py`` from the pinned 1.71.0.0
``uplc`` (``hPrint stderr err``: ``render . prettyPlcReadable`` of the
``CekEvaluationException``). uplc evaluates each program under semantics
variant G, as the Haskell ``uplc`` does by default, and its
:func:`uplc.pretty.errors.show_cek_exception` must reproduce the text
character for character, layout included. The executable reports a
``Term Name``, so the names print as :data:`uplc.pretty.readable.UNIQUES`.
"""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from uplc.cost_model import Budget, cost_models_for_variant
from uplc.evaluation_exception import CekEvaluationException
from uplc.machine import Machine
from uplc.pretty.errors import show_cek_exception
from uplc.pretty.readable import UNIQUES
from uplc.semantics import BuiltinSemanticsVariant
from uplc.tools import parse

sys.path.insert(0, str(Path(__file__).parent / "oracle"))
from cek_error_show_cases import CASES  # noqa: E402

GOLDEN = json.loads(
    (
        Path(__file__).parent / "golden" / "cek_error_show_1.71.0.0.golden.json"
    ).read_text()
)["cases"]

_MAX = 2**63 - 1


def _evaluate(program: str, budget):
    semvar = BuiltinSemanticsVariant.G
    cek, builtin = cost_models_for_variant(semvar)
    cpu, mem = budget or (_MAX, _MAX)
    m = Machine(Budget(cpu, mem), cek, builtin, semantics_variant=semvar)
    return m.eval(parse(program))


def test_golden_covers_every_case() -> None:
    assert set(GOLDEN) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_show_matches_haskell(name: str) -> None:
    case = CASES[name]
    expected = GOLDEN[name]
    assert (
        expected["program_sha256"]
        == hashlib.sha256(case["program"].encode()).hexdigest()
    )
    res = _evaluate(case["program"], case["budget"])
    assert isinstance(res.result, CekEvaluationException), res
    assert show_cek_exception(res.result, UNIQUES) + "\n" == expected["stderr"]


@pytest.mark.parametrize("kind", ["delay", "app", "data", "lam"])
def test_deep_terms_print_without_recursion(kind: str) -> None:
    """The printer and the layout are iterative: depth is bounded by memory, not the stack.

    The layout of nesting past the page is pinned by the ``deep_*`` goldens; here
    a term far deeper than Python's recursion limit renders, and its text
    without whitespace is the nesting itself.
    """
    from uplc.ast import (
        BuiltinInteger,
        Delay,
        Lambda,
        PlutusInteger,
        PlutusList,
        Variable,
        Apply,
    )
    from uplc.pretty.doc import render
    from uplc.pretty.readable import pretty_term

    n = 3 * sys.getrecursionlimit()
    if kind == "delay":
        t = BuiltinInteger(1)
        for _ in range(n):
            t = Delay(t)
        expected = "delay(" * (n - 1) + "delay1" + ")" * (n - 1)
    elif kind == "app":
        t = BuiltinInteger(1)
        for _ in range(n):
            t = Apply(Variable("f"), t)
        t = Lambda("f", t)
        expected = "\\i!0->" + "i!1(" * (n - 1) + "i!11" + ")" * (n - 1)
    elif kind == "data":
        t = PlutusInteger(1)
        for _ in range(n):
            t = PlutusList([t])
        expected = "List[" * n + "I1" + "]" * n
    else:
        t = BuiltinInteger(1)
        for i in range(n):
            t = Lambda(f"x{i}", t)
        expected = "\\" + "i!0" * n + "->1"
    text = render(pretty_term(t))
    assert "".join(text.split()) == expected


@pytest.mark.parametrize("digits", [1, 999, 1000, 1001, 4301, 9000, 25000])
def test_show_integer_ignores_the_host_digit_limit(digits: int) -> None:
    """Haskell shows any ``Integer``; ``str`` refuses past ``sys.set_int_max_str_digits``."""
    from uplc.pretty.readable import show_integer

    n = -(10 ** (digits - 1) + 7 * 10 ** (digits // 2) + 3)
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(0)
    try:
        expected = str(n)
    finally:
        sys.set_int_max_str_digits(old)
    sys.set_int_max_str_digits(4300)
    try:
        assert show_integer(n) == expected
    finally:
        sys.set_int_max_str_digits(old)
