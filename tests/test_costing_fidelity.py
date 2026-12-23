"""Costing fidelity against the Haskell ``uplc`` of plutus 1.71.0.0.

``tests/golden/costing_1.71.0.0.golden.json`` holds the outputs of the release
``uplc evaluate`` for the programs of ``tests/oracle/costing_cases.py``
(recorded with ``tests/oracle/record_costing.py``): saturating ``SatInt``
costing, element-by-element budget spending, the 200-step slippage, pair and
non-constant argument sizes, and multi-element size streams. Haskell prints the
spent budget in counting mode and the remaining budget in restricting mode, on
success and on failure alike; both are compared exactly.

``tests/golden/dump_cost_model_1.71.0.0.golden.json`` holds ``uplc
dump-cost-model -S <variant>`` for A to G (recorded with
``tests/oracle/record_dump_cost_model.py``): each variant's parsed cost models,
re-serialised by the parameter names they are applied by, must equal it.

The manifest test pins the vendored cost model files to plutus 1.71.0.0.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from uplc.cost_model import (
    Budget,
    CostModelApplyError,
    builtin_cost_model_for_variant,
    cek_machine_cost_model_for_variant,
    cost_models_for_variant,
    default_cost_model_params_for_variant,
    extract_cost_model_params,
)
from uplc.cost_stream import (
    add_cost_stream,
    min_cost_stream,
    sum_cost_stream,
    zip_cost_stream,
)
from uplc.machine import Machine
from uplc.sat_int import (
    MAX_BOUND,
    MIN_BOUND,
    divided_by,
    from_integer,
    minus,
    negate,
    plus,
    times,
)
from uplc.semantics import BuiltinSemanticsVariant as V
from uplc.ast import Program
from uplc.tools import dumps, parse
from uplc.transformer.debrujin_variables import DeBrujinVariableTransformer

sys.path.insert(0, str(Path(__file__).parent / "oracle"))
import costing_cases  # noqa: E402
from record_costing import normalize  # noqa: E402

GOLDEN = json.loads(
    (Path(__file__).parent / "golden" / "costing_1.71.0.0.golden.json").read_text()
)
CASES = costing_cases.cases()


def _db(program: Program) -> str:
    """The program printed with de Bruijn indices (names and layout ignored)."""
    text = dumps(DeBrujinVariableTransformer().visit(program))
    return normalize(re.sub(r"\(lam\s+\S+", "(lam _", text))


def test_golden_programs_are_current() -> None:
    assert set(GOLDEN) == set(CASES)
    for name, case in CASES.items():
        program = case["program"] + "\n"
        assert (
            GOLDEN[name]["program_sha256"]
            == hashlib.sha256(program.encode()).hexdigest()
        ), name


def _params():
    for name, entry in GOLDEN.items():
        for v in entry["variants"]:
            yield pytest.param(name, v, id=f"{name}::{v}")


@pytest.mark.parametrize("name,variant", list(_params()))
def test_costing_against_haskell(name: str, variant: str) -> None:
    entry = GOLDEN[name]
    expected = entry["variants"][variant]
    semvar = V[variant]
    if entry["mode"] == costing_cases.COUNTING:
        budget = Budget(1 << 256, 1 << 256)
    else:
        budget = Budget(*entry["budget"])
    machine = Machine(
        budget,
        cek_machine_cost_model_for_variant(semvar),
        builtin_cost_model_for_variant(semvar),
        semantics_variant=semvar,
    )
    res = machine.eval(parse(CASES[name]["program"]))
    failed = isinstance(res.result, Exception)
    assert not isinstance(res.result, NotImplementedError), res.result
    assert failed == (expected["rc"] != 0), res.result
    if not failed:
        version = CASES[name]["program"].split()[1]
        result = parse(
            dumps(Program(parse(CASES[name]["program"]).version, res.result))
        )
        assert _db(result) == _db(parse(f"(program {version} {expected['result']})")), (
            dumps(res.result),
            expected["result"],
        )
    if entry["mode"] == costing_cases.COUNTING:
        got = res.cost
    else:
        got = machine.remaining_budget
    assert (got.cpu, got.memory) == (expected["cpu"], expected["mem"])


# --- The vendored cost model files ------------------------------------------------------

#: SHA-256 of ``plutus-core/cost-model/data/*.json`` at plutus tag 1.71.0.0
#: (commit 261766ad1d582bce8c86bad1af7a3b0e5355b21c).
PLUTUS_1_71_COST_MODEL_SHA256 = {
    "builtinCostModelA.json": "52bcefd1fd7f8ffff7af00e38bc4ff795d2796979a55f499289fde3f2e4bb624",
    "builtinCostModelB.json": "d26b60526ad7567d0687bde5a49110e8e73ea5115259ace8a059f5d08a308f92",
    "builtinCostModelC.json": "7d2953ae324230f0fde0a3be92c5fd4de80a0e0c97425d21c9e8cf3c0700f9ff",
    "builtinCostModelD.json": "7bd2cdfd311c9c20fe7782b1e652bac6f46815e0a0a6961d210d1bb1c8c3159a",
    "builtinCostModelE.json": "90348f483e4647fcacf81a07339360ece4442630685eb405b8acf7c0a2471836",
    "cekMachineCostsA.json": "5457650b1e138f59888f2f7c486d8137fa0aa3c119b25931d130bbfd73e4a56f",
    "cekMachineCostsB.json": "37b37d3c544b9fad73a112af2c8d8a9116f8639ea6b2e879f20bfafa0529a051",
    "cekMachineCostsC.json": "37b37d3c544b9fad73a112af2c8d8a9116f8639ea6b2e879f20bfafa0529a051",
    "cekMachineCostsD.json": "37b37d3c544b9fad73a112af2c8d8a9116f8639ea6b2e879f20bfafa0529a051",
    "cekMachineCostsE.json": "37b37d3c544b9fad73a112af2c8d8a9116f8639ea6b2e879f20bfafa0529a051",
}
COST_MODEL_DIR = (
    Path(__file__).parent.parent / "uplc" / "cost_model_files" / "plutus-1.71.0.0"
)


def test_vendored_cost_models_match_plutus_1_71() -> None:
    files = {p.name for p in COST_MODEL_DIR.glob("*.json")}
    assert files == set(PLUTUS_1_71_COST_MODEL_SHA256)
    for name, digest in PLUTUS_1_71_COST_MODEL_SHA256.items():
        data = (COST_MODEL_DIR / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, name


DUMP_GOLDEN = json.loads(
    (
        Path(__file__).parent / "golden" / "dump_cost_model_1.71.0.0.golden.json"
    ).read_text()
)


def test_dump_golden_is_plutus_1_71() -> None:
    assert DUMP_GOLDEN["uplc_version"] == "1.71.0.0"
    assert sorted(DUMP_GOLDEN["variants"]) == list("ABCDEFG")


@pytest.mark.parametrize("variant", list("ABCDEFG"))
def test_parsed_cost_model_reserialises_to_haskell_dump(variant: str) -> None:
    # runDumpModel: Aeson.encode (defaultCostModelParamsForVariant semvar).
    semvar = V[variant]
    expected = DUMP_GOLDEN["variants"][variant]
    parsed = extract_cost_model_params(
        cek_machine_cost_model_for_variant(semvar),
        builtin_cost_model_for_variant(semvar),
    )
    assert parsed == expected
    assert default_cost_model_params_for_variant(semvar) == expected


@pytest.mark.parametrize("variant", list("ABCDEFG"))
def test_applying_haskell_dump_is_identity(variant: str) -> None:
    # applyCostModelParams with the model's own parameters changes nothing, and
    # each parameter is applied by its Haskell name: bumping one moves exactly
    # that parameter of the re-serialised model.
    semvar = V[variant]
    expected = DUMP_GOLDEN["variants"][variant]
    assert extract_cost_model_params(*cost_models_for_variant(semvar, expected)) == (
        expected
    )
    bumped = {k: v + 1 for k, v in expected.items()}
    assert extract_cost_model_params(*cost_models_for_variant(semvar, bumped)) == (
        bumped
    )


# --- Data.SatInt and CostStream semantics ----------------------------------------------
#
# Expected values follow from the definitions in Data/SatInt.hs and CostStream.hs
# (plutus-core 1.71.0.0); the end-to-end evidence is the golden test above.


def test_sat_int_saturates() -> None:
    assert plus(MAX_BOUND, 1) == MAX_BOUND
    assert minus(MIN_BOUND, 1) == MIN_BOUND
    assert times(MAX_BOUND, -2) == MIN_BOUND
    assert negate(MIN_BOUND) == MAX_BOUND
    assert from_integer(2**70) == MAX_BOUND
    assert from_integer(-(2**70)) == MIN_BOUND
    assert divided_by(7, 0) == MAX_BOUND
    assert divided_by(MAX_BOUND, 2) == MAX_BOUND
    assert divided_by(-7, 2) == -4


def test_cost_streams() -> None:
    assert add_cost_stream([1], [2]) == [3]
    assert sum_cost_stream(add_cost_stream([1, 2, 3], [10, 20])) == 36
    assert min_cost_stream([5, 5], [3, 1, 1]) == [3, 1, 1]
    assert min_cost_stream([1], [3, 4]) == [1]
    assert zip_cost_stream([1, 2], [7]) == [(1, 7), (2, 0)]


def test_unknown_cost_model_parameter_is_rejected() -> None:
    # applyParams: Map.mergeA ... (failMissing) -> CMUnknownParamError.
    with pytest.raises(CostModelApplyError):
        cost_models_for_variant(V.G, {"noSuchBuiltin-cpu-arguments": 1})
