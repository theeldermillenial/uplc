"""Builtin batch 6 (flat tags 87-100) against Haskell ``uplc`` 1.71.0.0.

``tests/golden/batch6_builtins.golden.json`` holds edge cases beyond the
conformance corpus: boundary keys and quantities for the ``Value`` builtins,
``expModInteger`` moduli and bounds, ``dropList`` with huge counts, array
indices outside ``Int``, multi-scalar multiplication with mismatched lists and
out-of-bound scalars. Each was evaluated by the plutus 1.71.0.0 release
``uplc`` (``uplc evaluate -c -S G``: counting mode, newest semantics, cost
model E) and the result text and budget recorded; a failure is recorded with
Haskell's message.

``tests/golden/value_array_constants.golden.json`` holds ``value`` and
``array`` constants that Haskell's parser accepts or rejects, with the flat
bytes of the accepted ones (``uplc convert --of flat``).

The rest of the file checks the pieces the corpus does not isolate: the cost
model's new costing functions and parameter names, the argument size measures,
and the ledger gate for tags 87-105.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import cbor2
import pytest

from uplc.ast import (
    BuiltIn,
    BuiltInFun,
    BuiltinArray,
    BuiltinInteger,
    BuiltinList,
    BuiltinValue,
    PlutusByteString,
    PlutusInteger,
    PlutusMap,
    Program,
)
from uplc.cost_model import (
    AboveAndBelowDiagonal,
    Budget,
    ConstOffDiagonal,
    ExpModCost,
    LinearCost,
    LinearInU,
    LinearInXAndY,
    LinearInY2,
    QuadraticInX,
    QuadraticInXAndY,
    QuadraticInYAndZ,
    WithInteractionInXAndY,
    builtin_cost_model_variant_e,
    default_builtin_cost_model_base,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
    parse_builtin_cost_model,
    parse_costing_fun,
    updated_builtin_cost_model_from_network_config,
    PLUTUS_1_71_COST_MODEL_DIR,
)
from uplc.ledger_api.param_name import param_names
from uplc.ledger_api.versions import PlutusLedgerLanguage
from uplc.machine import SAT_INT_MAX, argument_sizes
from uplc.semantics import NEWEST_SEMANTICS_VARIANT
from uplc.tools import (
    ScriptDecodeError,
    dumps,
    eval as uplc_eval,
    flatten,
    parse,
    unflatten,
)

GOLDEN = json.loads(
    (Path(__file__).parent / "golden" / "batch6_builtins.golden.json").read_text()
)
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)


def _evaluate(program: Program):
    return uplc_eval(
        program,
        budget=UNLIMITED,
        cek_machine_cost_model=default_cek_machine_cost_model_for_testing(),
        builtin_cost_model=default_builtin_cost_model_for_testing(),
        # The goldens were recorded with ``uplc evaluate -S G``.
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def _norm(s: str) -> str:
    """Text without whitespace: Haskell's pretty printer breaks and pads long constants.

    The golden programs hold no string constants with spaces.
    """
    return re.sub(r"\s+", "", s)


_FAILING = sorted(n for n, c in GOLDEN.items() if c["result"] == "evaluation failure")


@pytest.mark.parametrize("name", _FAILING)
def test_batch6_error_text_against_haskell(name: str) -> None:
    """The error text is Haskell's (``show`` of the ``CekEvaluationException``).

    The golden kept the start of ``uplc evaluate``'s stderr after its first
    line, with line breaks joined; compared with whitespace collapsed,
    ``uplc.pretty.errors`` must give the same text (the layout itself is
    checked in test_cek_error_show.py).
    """
    from uplc.pretty.errors import show_cek_exception
    from uplc.pretty.readable import UNIQUES

    case = GOLDEN[name]
    res = _evaluate(parse(case["program"]))
    shown = show_cek_exception(res.result, UNIQUES).split("\n", 1)[1]
    expected = " ".join(case["haskell_error"].split())
    assert " ".join(shown.split()).startswith(expected)


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_batch6_against_haskell(name: str) -> None:
    case = GOLDEN[name]
    res = _evaluate(parse(case["program"]))
    assert not isinstance(res.result, NotImplementedError), res.result
    if case["result"] == "evaluation failure":
        assert isinstance(
            res.result, Exception
        ), f"Haskell fails ({case['haskell_error']}), uplc returned {dumps(res.result)}"
        return
    assert not isinstance(res.result, Exception), repr(res.result)
    assert _norm(dumps(res.result)) == _norm(case["result"])
    assert (res.cost.cpu, res.cost.memory) == (case["cpu"], case["mem"])


def test_golden_covers_every_batch6_builtin() -> None:
    names = {
        BuiltInFun.ExpModInteger: "expModInteger",
        BuiltInFun.DropList: "dropList",
        BuiltInFun.LengthOfArray: "lengthOfArray",
        BuiltInFun.ListToArray: "listToArray",
        BuiltInFun.IndexArray: "indexArray",
        BuiltInFun.Bls12_381_G1_MultiScalarMul: "bls12_381_G1_multiScalarMul",
        BuiltInFun.Bls12_381_G2_MultiScalarMul: "bls12_381_G2_multiScalarMul",
        BuiltInFun.InsertCoin: "insertCoin",
        BuiltInFun.LookupCoin: "lookupCoin",
        BuiltInFun.UnionValue: "unionValue",
        BuiltInFun.ValueContains: "valueContains",
        BuiltInFun.ValueData: "valueData",
        BuiltInFun.UnValueData: "unValueData",
        BuiltInFun.ScaleValue: "scaleValue",
    }
    assert sorted(f.value for f in names) == list(range(87, 101))
    for name in names.values():
        assert any(k.startswith(name + "-") for k in GOLDEN), name


def test_spent_budget_saturates_like_satint() -> None:
    # dropList is costed on the literal count: the cost saturates at maxBound.
    res = _evaluate(parse(GOLDEN["dropList-big-int"]["program"]))
    assert res.cost.cpu == SAT_INT_MAX
    # In restricting mode the same program runs out of budget.
    assert isinstance(
        uplc_eval(parse(GOLDEN["dropList-big-int"]["program"])).result, Exception
    )


# --- Argument size measures ------------------------------------------------------


def test_list_memory_usage_is_its_length() -> None:
    # instance ExMemoryUsage [a] (ExMemoryUsage.hs:222-228): not the element sizes.
    xs = BuiltinList([BuiltinInteger(2**300), BuiltinInteger(1)])
    assert xs.ex_mem() == 2
    assert BuiltinList([], BuiltinInteger(0)).ex_mem() == 0


def test_wrapped_argument_measures() -> None:
    v = BuiltinValue(
        tuple((bytes([i]), tuple((bytes([j]), 1) for j in range(5))) for i in range(9))
    )
    # ValueMaxDepth: (integerLog2 9 + 1) + (integerLog2 5 + 1) = 4 + 3.
    assert (
        argument_sizes(
            BuiltInFun.InsertCoin,
            [BuiltinInteger(0), BuiltinInteger(0), BuiltinInteger(0), v],
        )[3]
        == 7
    )
    assert argument_sizes(BuiltInFun.LookupCoin, [v, v, BuiltinValue(())])[2] == 0
    # IntegerCostedLiterally: abs n.
    assert argument_sizes(
        BuiltInFun.DropList,
        [BuiltinInteger(-12345), BuiltinList([], BuiltinInteger(0))],
    ) == [12345, 0]
    # NumBytesCostedAsNumWords: ((abs n - 1) `div` 8) + 1.
    assert [
        argument_sizes(
            BuiltInFun.ReplicateByte, [BuiltinInteger(n), BuiltinInteger(0)]
        )[0]
        for n in (0, 1, 8, 9, 8192)
    ] == [0, 1, 1, 2, 1024]
    # Int: always 1.
    arr = BuiltinArray([BuiltinInteger(1)])
    assert argument_sizes(BuiltInFun.IndexArray, [arr, BuiltinInteger(2**62)]) == [1, 1]
    # DataNodeCount: one per node, leaves included.
    d = PlutusMap(
        (
            (
                PlutusByteString(b"\xaa"),
                PlutusMap(((PlutusByteString(b""), PlutusInteger(1)),)),
            ),
        )
    )
    assert argument_sizes(BuiltInFun.UnValueData, [d]) == [5]
    # ValueTotalSize is the default measure of a Value.
    assert argument_sizes(BuiltInFun.ValueData, [v]) == [45]
    # A wrong-typed argument falls back to the default measure (it fails when run).
    assert argument_sizes(BuiltInFun.UnValueData, [BuiltinInteger(5)]) == [1]


# --- Costing functions -------------------------------------------------------------


def test_new_costing_functions_follow_haskell() -> None:
    # CostingFun/Core.hs, plutus-core 1.71.0.0.
    q = QuadraticInXAndY(c00=10, c10=1, c01=2, c20=3, c11=4, c02=5, minimum=0)
    abd = AboveAndBelowDiagonal(q)
    assert abd.cost(2, 7) == q.cost(7, 2) == abd.cost(7, 2)
    off = ConstOffDiagonal(
        parse_costing_fun(
            {"type": "linear_in_x", "arguments": {"intercept": 1, "slope": 2}}
        )
    )
    off.model_off_diagonal.constant = 99
    assert off.cost(3, 3) == 7 and off.cost(3, 4) == 99
    em = ExpModCost(coefficient00=607153, coefficient11=231697, coefficient12=53144)
    base = 607153 + 231697 * 2 * 3 + 53144 * 2 * 3 * 3
    assert em.cost(3, 2, 3) == base
    assert em.cost(4, 2, 3) == base + base // 2  # a larger than m: +50%
    assert LinearInU(LinearCost(5, 7)).cost(9, 9, 9, 2) == 19
    assert LinearInXAndY(1, 2, 3).cost(10, 100) == 321
    assert LinearInY2(1, 2, 1000).cost(50, 4) == 9
    assert QuadraticInX(1, 2, 3).cost(4) == 1 + 8 + 48
    assert (
        WithInteractionInXAndY(c00=1, c10=2, c01=3, c11=4).cost(5, 6)
        == 1 + 10 + 18 + 120
    )
    assert QuadraticInYAndZ(c00=-100, minimum=7).cost(1, 2, 3) == 7


def test_diagonal_costing_functions_orientation() -> None:
    """ConstAboveDiagonal: the constant when ``x < y``; ConstBelowDiagonal: when ``x > y``.

    CostingFun/Core.hs:696-715. On the diagonal both run the inner model.
    """
    inner = {"type": "added_sizes", "arguments": {"intercept": 0, "slope": 1}}
    above = parse_costing_fun(
        {"type": "const_above_diagonal", "arguments": {"constant": 99, "model": inner}}
    )
    below = parse_costing_fun(
        {"type": "const_below_diagonal", "arguments": {"constant": 99, "model": inner}}
    )
    assert (above.cost(1, 2), above.cost(2, 2), above.cost(3, 2)) == (99, 4, 5)
    assert (below.cost(1, 2), below.cost(2, 2), below.cost(3, 2)) == (3, 4, 99)


def _flatten(prefix: str, obj, out: dict) -> None:
    """``flattenObject "-"`` of CostModelInterface.hs."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten(f"{prefix}-{k}" if prefix else k, v, out)
    elif isinstance(obj, int):
        out[prefix] = obj


def test_parameter_names_of_new_costing_functions() -> None:
    """Every PlutusV3 parameter name is a flattened key of cost model E, and
    loading E's flattened parameters onto the model shapes reproduces E."""
    raw = json.loads(
        (PLUTUS_1_71_COST_MODEL_DIR / "builtinCostModelE.json").read_text()
    )
    flat: dict = {}
    _flatten("", raw, flat)
    v3 = [
        n for n in param_names(PlutusLedgerLanguage.PlutusV3) if not n.startswith("cek")
    ]
    assert set(v3) <= set(flat)
    shapes = parse_builtin_cost_model(json.loads(json.dumps(raw)))
    for mode in ("cpu", "memory"):
        for fun in getattr(shapes, mode):
            getattr(shapes, mode)[fun] = _zeroed(getattr(shapes, mode)[fun])
    reloaded = updated_builtin_cost_model_from_network_config(shapes, flat)
    assert reloaded == builtin_cost_model_variant_e()


def _zeroed(f):
    """A copy of a costing function with every parameter set to 0."""
    import copy
    import dataclasses

    f = copy.deepcopy(f)
    for field in dataclasses.fields(f):
        v = getattr(f, field.name)
        if isinstance(v, int):
            setattr(f, field.name, 0)
        else:
            setattr(f, field.name, _zeroed(v))
    return f


def test_base_cost_model_has_the_19_new_builtins() -> None:
    base = default_builtin_cost_model_base()
    for tag in range(87, 106):
        fun = BuiltInFun(tag)
        assert fun in base.cpu and fun in base.memory, fun


def test_legacy_quadratic_parameter_names_still_load() -> None:
    # uplc's 2024-07-30 network configuration names the inner model of
    # divideInteger without the "-arguments-model" infix.
    m = parse_builtin_cost_model(
        {
            "divideInteger": json.loads(
                (PLUTUS_1_71_COST_MODEL_DIR / "builtinCostModelE.json").read_text()
            )["divideInteger"]
        }
    )
    legacy = {
        "divideInteger-cpu-arguments-constant": 1,
        "divideInteger-cpu-arguments-c00": 2,
        "divideInteger-cpu-arguments-c01": 0,
        "divideInteger-cpu-arguments-c02": 0,
        "divideInteger-cpu-arguments-c10": 0,
        "divideInteger-cpu-arguments-c11": 0,
        "divideInteger-cpu-arguments-c20": 0,
        "divideInteger-cpu-arguments-minimum": 0,
    }
    cpu = updated_builtin_cost_model_from_network_config(m, legacy).cpu[
        BuiltInFun.DivideInteger
    ]
    assert cpu.cost(1, 1) == 2


# --- The version gate --------------------------------------------------------------


def _builtin_script(fun: BuiltInFun) -> bytes:
    return flatten(Program((1, 1, 0), BuiltIn(fun)))


@pytest.mark.parametrize("tag", range(87, 106))
def test_new_builtins_decode_as_names(tag: int) -> None:
    prog = unflatten(_builtin_script(BuiltInFun(tag)), strict=True)
    assert prog.term.builtin is BuiltInFun(tag)


_V1_TO_V3 = (
    PlutusLedgerLanguage.PlutusV1,
    PlutusLedgerLanguage.PlutusV2,
    PlutusLedgerLanguage.PlutusV3,
)


@pytest.mark.parametrize("tag", range(87, 101))
def test_batch6_is_gated_at_van_rossem(tag: int) -> None:
    """``batch6`` is introduced at ``vanRossemPV`` (11) in V1, V2 and V3 (Versions.hs:291-307)."""
    raw = _builtin_script(BuiltInFun(tag))
    for ll in _V1_TO_V3:
        with pytest.raises(ScriptDecodeError) as e:
            unflatten(raw, ledger_language=ll, protocol_version=10)
        assert e.value.kind == "CBORDeserialiseError"
        unflatten(raw, ledger_language=ll, protocol_version=11)


@pytest.mark.parametrize("tag", range(101, 106))
def test_batch7_is_rejected_at_every_protocol_version(tag: int) -> None:
    """``batch7`` sits at ``futurePV`` (Versions.hs:311-313): no real protocol version has it."""
    raw = _builtin_script(BuiltInFun(tag))
    for ll in _V1_TO_V3:
        for pv in (9, 10, 11, 12, 1000):
            with pytest.raises(ScriptDecodeError) as e:
                unflatten(raw, ledger_language=ll, protocol_version=pv)
            assert e.value.kind == "CBORDeserialiseError"


def test_batch7_evaluates() -> None:
    """Tags 101-105 run in the machine, as in Haskell's ``uplc``; their recorded
    results are in tests/golden/semantics_variants.golden.json."""
    res = uplc_eval(
        parse("(program 1.1.0 [(builtin policies) (con value [])])"),
        cek_machine_cost_model=default_cek_machine_cost_model_for_testing(),
        builtin_cost_model=default_builtin_cost_model_for_testing(),
    )
    assert dumps(res.result) == "(con (list bytestring) [])"


# --- Value and array constants -------------------------------------------------------

CONSTANTS = json.loads(
    (Path(__file__).parent / "golden" / "value_array_constants.golden.json").read_text()
)


@pytest.mark.parametrize("name", sorted(CONSTANTS))
def test_value_and_array_constants_against_haskell(name: str) -> None:
    """Parse ``value``/``array`` constants as Haskell ``uplc`` 1.71.0.0 does.

    ``conValue`` (PlutusCore/Parser/Builtin.hs:172-220) rejects a non-canonical
    Value; an accepted constant must flat-encode to Haskell's bytes
    (``uplc convert --of flat``) and decode back.
    """
    case = CONSTANTS[name]
    if case["haskell"] == "parse error":
        with pytest.raises(Exception):
            parse(case["program"])
        return
    program = parse(case["program"])
    raw = bytes.fromhex(case["flat_hex"])
    assert cbor2.loads(flatten(program)) == raw
    assert dumps(unflatten(cbor2.dumps(raw), strict=True)) == dumps(program)


def test_case_on_value_and_array_fails() -> None:
    """``caseBuiltinDefault`` (Default/Universe.hs:991-1022) has no Value or array case."""
    for c in ("(con value [])", "(con (array integer) [1])"):
        res = _evaluate(parse(f"(program 1.1.0 (case {c} (lam x x)))"))
        assert isinstance(res.result, Exception)
