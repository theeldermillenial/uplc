"""Builtin semantics variants A-G and cost models A-E, checked against Haskell.

The goldens in ``tests/golden/semantics_variants.golden.json`` were recorded
from the plutus 1.71.0.0 release ``uplc`` (``uplc evaluate -c -S <variant>``);
``tests/oracle/semantics_variant_cases.py`` generates the programs and
``tests/oracle/record_semantics_variants.py`` records them. Every case is run
under the variant with that variant's cost model, and must give the same result
(or failure) and, on success, the same budget.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from uplc.ast import Program
from uplc.cost_model import (
    Budget,
    CekOp,
    COST_MODEL_NAMES,
    builtin_cost_model_for_variant,
    builtin_cost_model_named,
    cek_machine_cost_model_for_variant,
    cek_machine_cost_model_named,
    cost_models_for_variant,
    default_cost_model_params_for_variant,
)
from uplc.ledger_api.machine_parameters import (
    caser_for,
    machine_parameters_for,
    semantics_variant_for,
)
from uplc.ledger_api.param_name import param_names
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL
from uplc.semantics import (
    DEFAULT_SEMANTICS_VARIANT,
    NEWEST_SEMANTICS_VARIANT,
    BuiltinCaser,
    BuiltinSemanticsVariant as V,
    cost_model_name_for_variant,
)
from uplc.tools import dumps, eval as uplc_eval, parse
from uplc.transformer.debrujin_variables import DeBrujinVariableTransformer

sys.path.insert(0, str(Path(__file__).parent / "oracle"))
import semantics_variant_cases as cases_module  # noqa: E402

GOLDEN = json.loads(
    (Path(__file__).parent / "golden" / "semantics_variants.golden.json").read_text()
)
_PROGRAMS = {
    "variants": cases_module.variant_cases(),
    "batch7": cases_module.batch7_and_misc_cases(),
}
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)


def _normalize(text: str) -> str:
    # Whitespace-insensitive: Haskell's pretty printer breaks long terms over lines.
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", text))


def _db(program: Program) -> str:
    text = dumps(DeBrujinVariableTransformer().visit(program))
    return _normalize(re.sub(r"\(lam\s+\S+", "(lam _", text))


def _params():
    for set_name, cases in GOLDEN.items():
        for case, entry in cases.items():
            for v in entry["variants"]:
                yield pytest.param(set_name, case, v, id=f"{set_name}::{case}::{v}")


def _evaluate(program: Program, semvar: V):
    return uplc_eval(
        program,
        budget=UNLIMITED,
        semantics_variant=semvar,
        builtin_cost_model=builtin_cost_model_for_variant(semvar),
        cek_machine_cost_model=cek_machine_cost_model_for_variant(semvar),
    )


def test_golden_programs_are_current() -> None:
    for set_name, cases in GOLDEN.items():
        assert set(cases) == set(_PROGRAMS[set_name])
        for case, entry in cases.items():
            program = _PROGRAMS[set_name][case] + "\n"
            assert (
                entry["program_sha256"] == hashlib.sha256(program.encode()).hexdigest()
            ), case


@pytest.mark.parametrize("set_name,case,variant", list(_params()))
def test_variant_against_haskell(set_name: str, case: str, variant: str) -> None:
    expected = GOLDEN[set_name][case]["variants"][variant]
    semvar = V[variant]
    program = parse(_PROGRAMS[set_name][case])
    res = _evaluate(program, semvar)
    if expected["kind"] == "fail":
        assert isinstance(
            res.result, Exception
        ), f"Haskell fails, uplc gave {res.result}"
        assert not isinstance(res.result, NotImplementedError), res.result
        return
    assert not isinstance(res.result, Exception), f"uplc failed: {res.result!r}"
    actual = _normalize(dumps(res.result))
    if "result_sha256" in expected:
        compact = re.sub(r"\s+", "", actual)
        assert hashlib.sha256(compact.encode()).hexdigest() == expected["result_sha256"]
    elif actual != expected["result"]:
        version = ".".join(map(str, program.version))
        assert _db(parse(dumps(Program(program.version, res.result)))) == _db(
            parse(f"(program {version} {expected['result']})")
        ), (actual, expected["result"])
    assert (res.cost.cpu, res.cost.memory) == (expected["cpu"], expected["mem"])


# --- The conformance corpus under variants A-F -----------------------------------------

CORPUS = Path(__file__).parent / "conformance" / "plutus-1.71.0.0" / "evaluation"
CORPUS_GOLDEN = json.loads(
    (Path(__file__).parent / "golden" / "corpus_variants.golden.json").read_text()
)


def _corpus_params():
    for cid, entry in CORPUS_GOLDEN.items():
        for v in entry:
            yield pytest.param(cid, v, id=f"{cid}::{v}")


@pytest.mark.parametrize("cid,variant", list(_corpus_params()))
def test_corpus_under_variant(cid: str, variant: str) -> None:
    """The corpus (recorded for G) evaluated by Haskell under variants A-F."""
    expected = CORPUS_GOLDEN[cid][variant]
    case = CORPUS / cid
    program = parse((case / f"{case.name}.uplc").read_text())
    res = _evaluate(program, V[variant])
    if expected == ["fail"]:
        assert isinstance(
            res.result, Exception
        ), f"Haskell fails, uplc gave {res.result}"
        assert not isinstance(res.result, NotImplementedError), res.result
        return
    assert not isinstance(res.result, Exception), f"uplc failed: {res.result!r}"
    cpu, mem, result = expected
    version = ".".join(map(str, program.version))
    if result == "=G":
        result_program = (case / f"{case.name}.uplc.expected").read_text()
    else:
        result_program = f"(program {version} {result})"
    actual = Program(program.version, res.result)
    if _normalize(dumps(actual)) != _normalize(result_program):
        assert _db(parse(dumps(actual))) == _db(parse(result_program))
    assert (res.cost.cpu, res.cost.memory) == (cpu, mem)


# --- Variant and cost-model selection ------------------------------------------------


@pytest.mark.parametrize(
    "ll,pv,expected",
    [
        (LL.PlutusV1, 5, V.A),
        (LL.PlutusV1, 8, V.A),
        (LL.PlutusV1, 9, V.B),
        (LL.PlutusV1, 10, V.B),
        (LL.PlutusV1, 11, V.D),
        (LL.PlutusV1, 12, V.F),
        (LL.PlutusV2, 7, V.A),
        (LL.PlutusV2, 10, V.B),
        (LL.PlutusV2, 11, V.D),
        (LL.PlutusV2, 13, V.F),
        (LL.PlutusV3, 9, V.C),
        (LL.PlutusV3, 10, V.C),
        (LL.PlutusV3, 11, V.E),
        (LL.PlutusV3, 12, V.G),
        (LL.PlutusV4, 12, V.G),
    ],
)
def test_semantics_variant_for(ll, pv, expected) -> None:
    """``mkEvaluationContext`` of V1-V4 (PlutusLedgerApi/V*/EvaluationContext.hs)."""
    assert semantics_variant_for(ll, pv) == expected


def test_caser_for() -> None:
    """``defaultCaserBuiltinFor`` (PlutusLedgerApi/Common/Eval.hs:144-148)."""
    assert caser_for(10, (1, 1, 0)) == BuiltinCaser.UNAVAILABLE
    assert caser_for(11, (1, 1, 0)) == BuiltinCaser.NO_DATA
    assert caser_for(11, (1, 2, 0)) == BuiltinCaser.NO_DATA
    assert caser_for(12, (1, 1, 0)) == BuiltinCaser.NO_DATA
    assert caser_for(12, (1, 2, 0)) == BuiltinCaser.FULL


def test_case_on_builtin_values_needs_van_rossem() -> None:
    program = parse(
        "(program 1.1.0 (case (con integer 1) (con integer 10) (con integer 11)))"
    )
    ok = uplc_eval(program, builtin_caser=caser_for(11, program.version))
    assert dumps(ok.result) == "(con integer 11)"
    before = uplc_eval(program, builtin_caser=caser_for(10, program.version))
    assert isinstance(before.result, RuntimeError)


def test_cost_model_per_variant() -> None:
    """``cekCostModelForVariant`` (ExBudgetingDefaults.hs:144-152): F uses D, G uses E."""
    assert [cost_model_name_for_variant(v) for v in V] == list("ABCDEDE")
    assert cek_machine_cost_model_named("A").cpu[CekOp.Apply].constant == 23000
    for name in "BCDE":
        assert cek_machine_cost_model_named(name).cpu[CekOp.Apply].constant == 16000
    for name in COST_MODEL_NAMES:
        assert len(builtin_cost_model_named(name).cpu) == 106
    assert builtin_cost_model_for_variant(V.F) is builtin_cost_model_named("D")
    assert cek_machine_cost_model_for_variant(V.G) is cek_machine_cost_model_named("E")


def test_default_variants() -> None:
    assert NEWEST_SEMANTICS_VARIANT == V.G
    assert DEFAULT_SEMANTICS_VARIANT == V.C


@pytest.mark.parametrize("variant", list(V))
def test_default_params_reproduce_the_cost_model(variant) -> None:
    """Applying a variant's own flattened parameters gives back its cost model."""
    cek, builtin = cost_models_for_variant(
        variant, default_cost_model_params_for_variant(variant)
    )
    assert builtin == builtin_cost_model_for_variant(variant)
    assert cek == cek_machine_cost_model_for_variant(variant)


def test_machine_parameters_for_with_ledger_params() -> None:
    """``mkEvaluationContext``: tag the ledger's list, then apply it to the variant's model."""
    defaults = default_cost_model_params_for_variant(V.E)
    names = param_names(LL.PlutusV3)
    mp = machine_parameters_for(LL.PlutusV3, 11, [defaults[n] for n in names])
    assert mp.semantics_variant == V.E
    assert mp.builtin_cost_model == builtin_cost_model_named("E")
    assert mp.cek_machine_cost_model == cek_machine_cost_model_named("E")
    assert mp.builtin_caser((1, 1, 0)) == BuiltinCaser.NO_DATA
    # A changed parameter reaches the model.
    params = [defaults[n] for n in names]
    params[names.index("cekApplyCost-exBudgetCPU")] = 12345
    mp = machine_parameters_for(LL.PlutusV3, 11, params)
    assert mp.cek_machine_cost_model.cpu[CekOp.Apply].constant == 12345
    # Too few parameters: the missing ones are maxBound (tagWithParamNames).
    mp = machine_parameters_for(LL.PlutusV3, 11, params[:-1])
    last = names[-1]
    assert last.startswith("cek") or (2**63 - 1) in _leaves(mp.builtin_cost_model)


def _leaves(model) -> set:
    import dataclasses

    out: set = set()

    def walk(f):
        for field in dataclasses.fields(f):
            v = getattr(f, field.name)
            if isinstance(v, int):
                out.add(v)
            elif dataclasses.is_dataclass(v):
                walk(v)

    for fun in model.cpu.values():
        walk(fun)
    for fun in model.memory.values():
        walk(fun)
    return out
