"""plutus-ledger-api 1.71.0.0's evaluation entry points (``PlutusLedgerApi.Common.Eval``).

Ports, case for case:

* ``plutus-ledger-api/test/Spec/Eval.hs``: ``testAPI`` (the scope-checking
  cases of ``UntypedPlutusCore.Test.DeBruijn.Bad`` through the whole ledger
  path: ``serialiseUPLC``, ``deserialiseScript``, ``mkEvaluationContext``,
  ``evaluateScriptRestricting``), ``dataCaseRequiresCore120`` and
  ``evaluationContextCacheIsComplete``;
* ``plutus-ledger-api/test/Spec/CostModelParams.hs``: "context length" and
  "context length (v4)" (the ``mkEvaluationContext`` halves);
* ``plutus-ledger-api/test/Spec/ScriptDecodeError.hs`` and
  ``plutus-core/test/.../Spec/CBOR/DeserialiseFailureInfo.hs`` (the
  ``Pretty`` texts; the cborg interpretation cases need cborg itself and are
  in the part-4 ledger-oracle golden).

Left out on purpose: ``evaluationContextNoThunks`` (a GHC heap check, with no
counterpart in Python) and ``testUnlifting`` (commented out in 1.71.0.0).

The CBOR-layer table below holds ``deserialiseScript``'s answers, taken from
plutus-ledger-api 1.71.0.0 itself; the part-4 golden pins them again.

The ``costParams`` of ``Spec/Eval.hs`` is ``Map.elems
defaultCostModelParamsForTesting``: the values of cost model E in ascending
parameter-name order, of which each language takes as many as it has names.
"""

from __future__ import annotations

import cbor2
import pytest

from uplc.ast import (
    Apply,
    BuiltIn,
    BuiltInFun,
    BuiltinBool,
    BuiltinString,
    BuiltinUnit,
    Case,
    Delay,
    Force,
    Lambda,
    PlutusConstr,
    Program,
    Variable,
)
from uplc.cost_model import Budget, default_cost_model_params_for_variant
from uplc.flat_encoder import encode_program
from uplc.ledger_api.eval import (
    CekError,
    CodecError,
    DeBruijnError,
    FreeIndex,
    InvalidReturnValue,
    VerboseMode,
    evaluate_script_counting,
    evaluate_script_restricting,
    to_machine_parameters,
)
from uplc.ledger_api.evaluation_context import mk_evaluation_context
from uplc.ledger_api.param_name import CostModelApplyWarn, param_names
from uplc.ledger_api.protocol_versions import (
    dijkstra_pv,
    future_pv,
    KNOWN_PVS,
    van_rossem_pv,
    vasil_pv,
)
from uplc.ledger_api.serialised_script import (
    CBORDeserialiseError,
    DeserialiseFailureInfo,
    EndOfInput,
    ExpectedBytes,
    LedgerLanguageNotAvailableError,
    OtherReason,
    PlutusCoreLanguageNotAvailableError,
    RemainderError,
    deserialise_script,
)
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL
from uplc.tools import unflatten
from uplc.semantics import BuiltinSemanticsVariant as V

PLC_100 = (1, 0, 0)
PLC_110 = (1, 1, 0)
PLC_120 = (1, 2, 0)
#: ``enormousBudget`` (ExBudget.hs:233-234): ``maxBound`` CPU and memory, restricting.
ENORMOUS = Budget(2**63 - 1, 2**63 - 1)


# --- helpers (de Bruijn terms as Test.DeBruijn.Good/Bad build them) ----------------------


def _var(i: int) -> Variable:
    return Variable(str(i))


def _lam0(body):
    """``lamAbs0 = LamAbs () (DeBruijn 0)``: the binder's index is not encoded in flat."""
    return Lambda("_", body)


def _app(f, *args):
    for a in args:
        f = Apply(f, a)
    return f


TRUE = BuiltinBool(True)
UNIT = BuiltinUnit()
VAR0 = _var(0)
FUN0VAR0 = _lam0(VAR0)
CONST0 = _lam0(_lam0(_var(2)))
ITE = Force(BuiltIn(BuiltInFun.IfThenElse))
ITE_STRICT0 = _app(ITE, TRUE, TRUE, VAR0)
ITE_LAZY0 = _app(ITE, TRUE, Delay(TRUE), Delay(VAR0))


def serialise_uplc(version, term) -> bytes:
    """``serialiseUPLC $ Program () version t`` for a de Bruijn term."""
    return cbor2.dumps(encode_program(Program(version, term), named=False))


def _cost_params() -> list:
    """``Map.elems (fromJust defaultCostModelParamsForTesting)`` (cost model E)."""
    params = default_cost_model_params_for_variant(V.E)
    return [params[k] for k in sorted(params)]


def mk_evaluation_context_v(ll):
    """``mkEvaluationContextV ll``: ``take (lengthParamNamesV ll) costParams``."""
    ctx, _warnings = mk_evaluation_context(ll, _cost_params()[: len(param_names(ll))])
    return ctx


def _ledger_order_params(ll, semvar) -> list:
    """``costModelParamsForTesting`` of ``PlutusLedgerApi.Test.V<n>.EvaluationContext``."""
    defaults = default_cost_model_params_for_variant(semvar)
    return [defaults[n] for n in param_names(ll)]


# --- Spec/Eval.hs: testAPI -------------------------------------------------------------


def eval_api(pv, term, version=PLC_100):
    """``evalAPIWithVersion version pv t`` (PlutusV1, ``Quiet``, ``enormousBudget``)."""
    ss = serialise_uplc(version, term)
    s = deserialise_script(LL.PlutusV1, pv, ss)
    ctx, _ = mk_evaluation_context(LL.PlutusV1, _ledger_order_params(LL.PlutusV1, V.B))
    return evaluate_script_restricting(
        LL.PlutusV1, pv, VerboseMode.Quiet, ctx, ENORMOUS, s, []
    )


@pytest.mark.parametrize(
    "name,term",
    [
        ("delay0", Delay(VAR0)),
        ("fun0var0", FUN0VAR0),
        ("const0var0", _app(CONST0, UNIT, FUN0VAR0)),
        ("iteLazy0", ITE_LAZY0),
        ("iteStrict0", ITE_STRICT0),
    ],
)
def test_v1_api_fails_at_scope_checking(name, term) -> None:
    """``testWith "v1-api" (evalAPI vasilPV)``: every case is ``False``, "fails at scopechecking"."""
    logs, result = eval_api(vasil_pv, term)
    assert isinstance(result, DeBruijnError), result
    assert result.error == FreeIndex(0)
    assert logs == []


# --- Spec/Eval.hs: dataCaseRequiresCore120 -------------------------------------------------

DATA_CASE = Case(PlutusConstr(0, []), [_lam0(UNIT)])
UNIT_CASE = Case(UNIT, [UNIT])


def _eval_case(ll, ctx, plc_version, pv, term):
    try:
        decoded = deserialise_script(ll, pv, serialise_uplc(plc_version, term))
    except Exception:
        return (False, False)
    _, counting = evaluate_script_counting(ll, pv, VerboseMode.Quiet, ctx, decoded, [])
    _, restricting = evaluate_script_restricting(
        ll, pv, VerboseMode.Quiet, ctx, ENORMOUS, decoded, []
    )
    return (isinstance(counting, Budget), isinstance(restricting, Budget))


@pytest.mark.parametrize("ll", list(LL))
def test_data_case_requires_core_120(ll) -> None:
    """``case on Data.Constr requires PV12 and Core 1.2.0``."""
    ctx = mk_evaluation_context_v(ll)
    assert _eval_case(ll, ctx, PLC_110, dijkstra_pv, UNIT_CASE) == (True, True)
    assert _eval_case(ll, ctx, PLC_110, dijkstra_pv, DATA_CASE) == (False, False)
    assert _eval_case(ll, ctx, PLC_120, dijkstra_pv, DATA_CASE) == (True, True)
    if ll != LL.PlutusV4:
        assert _eval_case(ll, ctx, PLC_110, van_rossem_pv, UNIT_CASE) == (True, True)
        assert _eval_case(ll, ctx, PLC_110, van_rossem_pv, DATA_CASE) == (False, False)
        assert _eval_case(ll, ctx, PLC_120, van_rossem_pv, DATA_CASE) == (False, False)


# --- Spec/Eval.hs: evaluationContextCacheIsComplete ------------------------------------------


@pytest.mark.parametrize("ll", list(LL))
def test_evaluation_context_cache_is_complete(ll) -> None:
    """``toMachineParameters`` never throws for ``futurePV : knownPVs``."""
    ctx = mk_evaluation_context_v(ll)
    for pv in [future_pv, *KNOWN_PVS]:
        to_machine_parameters(pv, PLC_120, ctx)


# --- Spec/CostModelParams.hs: context length ---------------------------------------------


@pytest.mark.parametrize("ll", [LL.PlutusV3, LL.PlutusV4])
def test_context_length(ll) -> None:
    """``context length`` / ``context length (v4)``: exact length, and one more warns."""
    values = _ledger_order_params(ll, V.G)
    _ctx, warnings = mk_evaluation_context(ll, values)
    assert warnings == []
    n = len(param_names(ll))
    _ctx, warnings = mk_evaluation_context(ll, values + [1])
    assert warnings == [CostModelApplyWarn("CMTooManyParamsWarn", n, n + 1)]


# --- Spec/ScriptDecodeError.hs and Spec/CBOR/DeserialiseFailureInfo.hs -----------------------


def test_pretty_cbor_deserialise_error() -> None:
    err = CBORDeserialiseError(DeserialiseFailureInfo(12345, EndOfInput))
    assert str(err) == (
        "Failed to deserialise a script: CBOR deserialisation failed "
        "at the offset 12345 for the following reason: reached the end "
        "of input while more data was expected."
    )


def test_pretty_remainder_error() -> None:
    assert str(RemainderError(b"bytes")) == (
        "Script was successfully deserialised, but 5 more bytes were "
        "encountered after the script's position."
    )


def test_pretty_ledger_language_not_available_error() -> None:
    err = LedgerLanguageNotAvailableError(LL.PlutusV2, 9, 7)
    assert str(err) == (
        "Your script has a Plutus Ledger Language version of PlutusV2. "
        "This is not yet supported by the current major protocol version 7. "
        "The major protocol version that introduces this "
        "Plutus Ledger Language is 9."
    )


def test_pretty_plutus_core_language_not_available_error() -> None:
    err = PlutusCoreLanguageNotAvailableError(PLC_100, LL.PlutusV2, 7)
    assert str(err) == (
        "Your script has a Plutus Core version of 1.0.0. "
        "This is not supported in PlutusV2 and major protocol version 7."
    )


@pytest.mark.parametrize(
    "reason,text",
    [
        (EndOfInput, "reached the end of input while more data was expected."),
        (ExpectedBytes, "the bytes inside the input are malformed."),
        (OtherReason("expected bool"), "expected bool"),
    ],
)
def test_pretty_deserialise_failure_info(reason, text) -> None:
    info = DeserialiseFailureInfo(123425678900000, reason)
    assert info.pretty() == (
        "CBOR deserialisation failed at the offset 123425678900000 "
        "for the following reason: " + text
    )


# --- the CBOR layer: cborg's ``decodeBytes`` -----------------------------------------

# ``deserialiseScript`` of plutus-ledger-api 1.71.0.0 (the cardano-node 11.2.4
# pin) on each input, run against the Haskell library itself; the expected
# value is its ``show`` (dfOffset, dfReason), or None where it accepts. The
# indefinite-length bytestring 0x5f is ``TkBytesBegin``, which ``decodeBytes``
# rejects: before this table uplc accepted it, an accept/reject split.
_CBOR_LAYER_HASKELL = [
    # indefinite-length bytestrings: expected bytes at 0, in every language
    ("5f450101004981ff", LL.PlutusV1, (0, "ExpectedBytes")),
    ("5f450101004981ff", LL.PlutusV2, (0, "ExpectedBytes")),
    ("5f450101004981ff", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5f41014401004981ff", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5fff", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5f40ff", LL.PlutusV1, (0, "ExpectedBytes")),
    ("5f", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5f00", LL.PlutusV3, (0, "ExpectedBytes")),
    # other first tokens
    ("c2450101004981", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5c", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5d", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5e", LL.PlutusV3, (0, "ExpectedBytes")),
    ("60", LL.PlutusV3, (0, "ExpectedBytes")),
    # a 64-bit length that does not fit an Int
    ("5b80000000000000000101004981", LL.PlutusV3, (0, "ExpectedBytes")),
    ("5bffffffffffffffff0101004981", LL.PlutusV3, (0, "ExpectedBytes")),
    # no input, or a header cut short: end of input at 0
    ("", LL.PlutusV3, (0, "EndOfInput")),
    ("58", LL.PlutusV3, (0, "EndOfInput")),
    ("5900", LL.PlutusV3, (0, "EndOfInput")),
    ("5b0000", LL.PlutusV3, (0, "EndOfInput")),
    # a payload cut short: end of input just after the header
    ("4a0102", LL.PlutusV3, (1, "EndOfInput")),
    ("41", LL.PlutusV3, (1, "EndOfInput")),
    ("58200101010101", LL.PlutusV3, (2, "EndOfInput")),
    ("590100010100", LL.PlutusV3, (3, "EndOfInput")),
    ("5a000001000101004981", LL.PlutusV3, (5, "EndOfInput")),
    ("5a800000000101004981", LL.PlutusV3, (5, "EndOfInput")),
    ("5b00000000800000000101004981", LL.PlutusV3, (9, "EndOfInput")),
    ("5b7fffffffffffffff0101004981", LL.PlutusV3, (9, "EndOfInput")),
    # non-preferred length encodings are accepted
    ("58050101004981", LL.PlutusV3, None),
    ("5900050101004981", LL.PlutusV1, None),
]


@pytest.mark.parametrize("hex_, ll, expected", _CBOR_LAYER_HASKELL)
def test_cbor_layer_matches_haskell(hex_, ll, expected) -> None:
    data = bytes.fromhex(hex_)
    if expected is None:
        deserialise_script(ll, 10, data)
        unflatten(data, strict=True)
        return
    offset, reason = expected
    with pytest.raises(CBORDeserialiseError) as exc:
        deserialise_script(ll, 10, data)
    assert exc.value.show() == (
        f"CBORDeserialiseError (DeserialiseFailureInfo {{dfOffset = {offset}, "
        f"dfReason = {reason}}})"
    )
    # ``unflatten(strict=True)`` shares the CBOR layer.
    with pytest.raises(CBORDeserialiseError) as exc:
        unflatten(data, strict=True)
    assert exc.value.show() == (
        f"CBORDeserialiseError (DeserialiseFailureInfo {{dfOffset = {offset}, "
        f"dfReason = {reason}}})"
    )


# dWord64's ``wordErr v`` (``PlutusCore.Flat.Decoder.Strict.lastStep``): a de
# Bruijn index whose tenth 7-bit group overflows. Haskell's text, from
# plutus-ledger-api 1.71.0.0, is ``BadEncoding (<env>) "<message>"``; the
# message and the offset are the parts uplc reproduces (the Env holds
# pointers).
_WORD64_HASKELL = [
    ("4f0101000ffffffffffffffffff03020", 18446744073709551615),
    ("4f0101000ffffffffffffffffff02020", 9223372036854775807),
    ("4f0101000ffffffffffffffffff81020", 18446744073709551615),
    ("4f0101000ffffffffffffffffff80020", 9223372036854775807),
    ("4f010100085808080808080808003020", 9223372036854775813),
]


@pytest.mark.parametrize("hex_, shown", _WORD64_HASKELL)
def test_word64_overflow_message_matches_haskell(hex_, shown) -> None:
    with pytest.raises(CBORDeserialiseError) as exc:
        deserialise_script(LL.PlutusV3, 10, bytes.fromhex(hex_))
    assert exc.value.info.offset == 16
    assert exc.value.info.reason == OtherReason(
        f"Unexpected extra byte in unsigned integer{shown}"
    )


# --- the rest of the ledger path ----------------------------------------------------------


def test_v3_must_return_unit() -> None:
    """``processLogsAndErrors``: a non-unit result is ``InvalidReturnValue`` from PlutusV3 on."""
    ctx = mk_evaluation_context_v(LL.PlutusV3)
    script = deserialise_script(LL.PlutusV3, 10, serialise_uplc(PLC_110, TRUE))
    _, res = evaluate_script_restricting(
        LL.PlutusV3, 10, VerboseMode.Quiet, ctx, ENORMOUS, script, []
    )
    assert isinstance(res, InvalidReturnValue)
    ctx1 = mk_evaluation_context_v(LL.PlutusV1)
    script = deserialise_script(LL.PlutusV1, 10, serialise_uplc(PLC_100, TRUE))
    _, res = evaluate_script_restricting(
        LL.PlutusV1, 10, VerboseMode.Quiet, ctx1, ENORMOUS, script, []
    )
    assert isinstance(res, Budget)


def test_plc_version_checked_in_phase_two() -> None:
    """``mkTermToEvaluate``: a 1.1.0 program is ``CodecError`` in PlutusV1 before Chang."""
    ctx = mk_evaluation_context_v(LL.PlutusV1)
    script = deserialise_script(LL.PlutusV1, 8, serialise_uplc(PLC_110, UNIT))
    logs, res = evaluate_script_restricting(
        LL.PlutusV1, 8, VerboseMode.Verbose, ctx, ENORMOUS, script, []
    )
    assert isinstance(res, CodecError)
    assert res.error == PlutusCoreLanguageNotAvailableError(PLC_110, LL.PlutusV1, 8)
    assert logs == []


def test_logs_kept_on_failure_and_dropped_when_quiet() -> None:
    """``tell logs`` runs before the verdict; ``Quiet`` is ``noEmitter``."""
    ctx = mk_evaluation_context_v(LL.PlutusV3)
    trace = _app(
        Force(BuiltIn(BuiltInFun.Trace)),
        BuiltinString("hello"),
        Force(Delay(TRUE)),
    )
    script = deserialise_script(LL.PlutusV3, 10, serialise_uplc(PLC_110, trace))
    logs, res = evaluate_script_restricting(
        LL.PlutusV3, 10, VerboseMode.Verbose, ctx, ENORMOUS, script, []
    )
    assert isinstance(res, InvalidReturnValue)
    assert logs == ["hello"]
    logs, res = evaluate_script_restricting(
        LL.PlutusV3, 10, VerboseMode.Quiet, ctx, ENORMOUS, script, []
    )
    assert logs == [] and isinstance(res, InvalidReturnValue)


def test_cek_error_shows_with_named_de_bruijn() -> None:
    """``show (CekError e)``: no parentheses, the cause in ``i!<index>`` names."""
    ctx = mk_evaluation_context_v(LL.PlutusV3)
    term = Force(_lam0(_var(1)))
    script = deserialise_script(LL.PlutusV3, 10, serialise_uplc(PLC_110, term))
    _, res = evaluate_script_restricting(
        LL.PlutusV3, 10, VerboseMode.Quiet, ctx, ENORMOUS, script, []
    )
    assert isinstance(res, CekError)
    assert res.show() == (
        "CekError An error has occurred:\n"
        "Attempted to instantiate a non-polymorphic term.\n"
        "Caused by: \\i!0 -> i!1"
    )
