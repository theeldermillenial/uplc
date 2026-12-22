"""Plutus 1.71.0.0 conformance corpus as a test tier.

The corpus in ``tests/conformance/plutus-1.71.0.0/evaluation`` is copied
verbatim from ``plutus-conformance/test-cases/uplc/evaluation`` of the
``IntersectMBO/plutus`` repository at tag ``1.71.0.0`` (Apache-2.0, see the
``LICENSE`` and ``NOTICE`` next to it). Plutus 1.71.0.0 is the version linked by
cardano-node 11.2.4.

Each case directory ``<case>/`` holds, all produced by the Haskell ``uplc``:

* ``<case>.uplc``: the program, in textual syntax;
* ``<case>.uplc.expected``: the evaluated program, or ``evaluation failure``,
  or ``parse/decode error``;
* ``<case>.budget.expected``: the CEK budget, or one of the failure markers;
* ``<case>.flat`` / ``<case>.flat.expected``: the flat encodings of the
  program and of its result, or a failure marker.

Four tiers run per case:

* ``eval``: parse, evaluate, compare the result with ``.uplc.expected``
  (alpha-equivalence, as the Haskell runner compares);
* ``budget``: the consumed budget equals ``.budget.expected``;
* ``flat``: the ``.flat`` input is accepted or rejected as Haskell did
  (``decodeFlatProg``: an unrestricted flat decode, then un-de-Bruijn, so a
  free variable is a decode error), is alpha-equivalent to the ``.uplc`` text
  and re-encodes to the identical bytes;
* ``flat_expected``: the Haskell-encoded result decodes, is alpha-equivalent to
  ``.uplc.expected`` and re-encodes to the identical bytes.

Cases uplc does not pass yet are listed in ``known_failures_1.71.0.0.txt`` and
marked ``xfail(strict=True)``: a regression fails the suite, and so does a
newly passing case until it is taken off the list. Set
``UPLC_CONFORMANCE_IGNORE_KNOWN=1`` to run every case as a plain test (for
counting). ``python tests/conformance/count.py`` prints the per-tier counts.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import cbor2
import pytest

from uplc.ast import Program
from uplc.cost_model import (
    Budget,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
)
from uplc.semantics import NEWEST_SEMANTICS_VARIANT
from uplc.tools import dumps, eval as uplc_eval, flatten, parse, unflatten
from uplc.transformer.debrujin_variables import DeBrujinVariableTransformer

CONFORMANCE = Path(__file__).parent / "conformance"
CORPUS = CONFORMANCE / "plutus-1.71.0.0" / "evaluation"
KNOWN_FAILURES = CONFORMANCE / "known_failures_1.71.0.0.txt"

# shownEvaluationFailure / shownParseError
# (plutus-conformance/src/PlutusConformance/Common.hs).
EVALUATION_FAILURE = "evaluation failure"
PARSE_ERROR = "parse/decode error"
_BUDGET_RE = re.compile(r"\{cpu:\s*(\d+)\s*\|\s*mem:\s*(\d+)\s*\}")


def _cases() -> list[Path]:
    return sorted(p.parent for p in CORPUS.rglob("*.uplc") if p.stem == p.parent.name)


CASES = _cases()


def case_id(case: Path) -> str:
    return case.relative_to(CORPUS).as_posix()


def _known_failures() -> set[str]:
    if os.environ.get("UPLC_CONFORMANCE_IGNORE_KNOWN") or not KNOWN_FAILURES.exists():
        return set()
    lines = KNOWN_FAILURES.read_text().splitlines()
    return {l.strip() for l in lines if l.strip() and not l.startswith("#")}


_KNOWN = _known_failures()


def _params(tier: str, cases: list[Path]):
    out = []
    for c in cases:
        cid = f"{tier}::{case_id(c)}"
        marks = (
            [pytest.mark.xfail(strict=True, reason="known failure")]
            if cid in _KNOWN
            else []
        )
        out.append(pytest.param(c, id=cid, marks=marks))
    return out


def _read(case: Path, suffix: str) -> str:
    return (case / f"{case.name}{suffix}").read_text(encoding="utf-8").strip()


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _de_bruijn_text(program: Program) -> str:
    """The program with de Bruijn indices and blank binders: alpha-equivalence."""
    text = dumps(DeBrujinVariableTransformer().visit(program))
    return _normalize(re.sub(r"\(lam\s+\S+", "(lam _", text))


def _alpha_equivalent(a: Program, b: Program) -> bool:
    return _de_bruijn_text(a) == _de_bruijn_text(b)


#: The Haskell runner evaluates in ``counting`` mode, with no budget limit
#: (PlutusConformance/CekEvaluator.hs:60); this budget is never exhausted.
UNLIMITED_BUDGET = Budget(cpu=1 << 256, memory=1 << 256)


def _evaluate(program: Program):
    """Evaluate as ``PlutusConformance.Common.runUplcEvalTests`` does.

    It runs the CEK machine in ``counting`` mode (no budget limit) with
    ``defaultCostModelParamsForTesting`` (``defaultCostModelParamsE``:
    ``builtinCostModelE.json`` and ``cekMachineCostsE.json``,
    ExBudgetingDefaults.hs:299-300 of plutus-core 1.71.0.0) and the newest
    builtin semantics (variant G). The spent budget saturates at ``maxBound :: SatInt``.
    """
    return uplc_eval(
        program,
        budget=UNLIMITED_BUDGET,
        cek_machine_cost_model=default_cek_machine_cost_model_for_testing(),
        builtin_cost_model=default_builtin_cost_model_for_testing(),
        # ``def :: BuiltinSemanticsVariant DefaultFun`` = ``maxBound`` = G
        # (PlutusConformance/CekEvaluator.hs:54-58, Builtins.hs:2564-2565).
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def test_corpus_is_present():
    assert len(CASES) >= 1000


@pytest.mark.parametrize("case", _params("eval", CASES))
def test_eval(case: Path):
    source = _read(case, ".uplc")
    expected = _read(case, ".uplc.expected")
    try:
        program = parse(source)
        # mkCekEvaluator runs deBruijnTerm before evaluating and reports a
        # free variable as a decode error (PlutusConformance/CekEvaluator.hs:62-66).
        DeBrujinVariableTransformer().visit(program)
    except Exception as e:
        # The Haskell runner shows a parse failure as ``parse/decode error``.
        assert expected == PARSE_ERROR, f"uplc failed to parse: {e}"
        return
    assert expected != PARSE_ERROR, "Haskell rejects this program, uplc parsed it"
    result = _evaluate(program).result
    if isinstance(result, NotImplementedError):
        pytest.fail(f"not implemented in uplc: {result}")
    if isinstance(result, Exception):
        assert expected == EVALUATION_FAILURE, f"evaluation failed: {result!r}"
        return
    assert expected != EVALUATION_FAILURE, "Haskell fails this evaluation, uplc did not"
    actual = Program(program.version, result)
    if _normalize(dumps(actual)) == _normalize(expected):
        return
    # The machine returns closures with their environment; Haskell discharges
    # it into the term. ``dumps`` discharges, so compare the printed result.
    assert _alpha_equivalent(parse(dumps(actual)), parse(expected)), (
        f"result mismatch\n  expected: {_normalize(expected)}\n"
        f"  actual:   {_normalize(dumps(actual))}"
    )


@pytest.mark.parametrize("case", _params("budget", CASES))
def test_budget(case: Path):
    raw = _read(case, ".budget.expected")
    m = _BUDGET_RE.search(raw)
    if m is None:
        assert raw in (PARSE_ERROR, EVALUATION_FAILURE), raw
        # No budget to compare: the eval tier checks the failure itself.
        return
    expected = (int(m.group(1)), int(m.group(2)))
    program = parse(_read(case, ".uplc"))
    cost = _evaluate(program).cost
    assert (cost.cpu, cost.memory) == expected


FLAT_CASES = [c for c in CASES if (c / f"{c.name}.flat").exists()]


def _decode_flat(raw: bytes) -> Program:
    """``decodeFlatProg``: a strict flat decode, then un-de-Bruijn."""
    return unflatten(cbor2.dumps(raw), strict=True)


@pytest.mark.parametrize("case", _params("flat", FLAT_CASES))
def test_flat(case: Path):
    raw = (case / f"{case.name}.flat").read_bytes()
    expected = (case / f"{case.name}.flat.expected").read_bytes()
    if expected.strip() == PARSE_ERROR.encode():
        with pytest.raises(Exception):
            _decode_flat(raw)
        return
    program = _decode_flat(raw)
    assert _alpha_equivalent(program, parse(_read(case, ".uplc")))
    assert cbor2.loads(flatten(program)) == raw


FLAT_OUTPUT_CASES = [
    c
    for c in FLAT_CASES
    if (c / f"{c.name}.flat.expected").read_bytes().strip()
    not in (PARSE_ERROR.encode(), EVALUATION_FAILURE.encode())
]


@pytest.mark.parametrize("case", _params("flat_expected", FLAT_OUTPUT_CASES))
def test_flat_expected(case: Path):
    raw = (case / f"{case.name}.flat.expected").read_bytes()
    program = _decode_flat(raw)
    assert _alpha_equivalent(program, parse(_read(case, ".uplc.expected")))
    assert cbor2.loads(flatten(program)) == raw
