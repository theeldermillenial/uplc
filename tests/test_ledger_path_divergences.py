"""Pins entries 1 to 3 of ``docs/divergences.md``: the ledger path is exact, the tooling is not.

The ledger path (``deserialise_script``, ``evaluate_script_restricting``,
``evaluate_script_counting``) must give plutus-ledger-api 1.71.0.0's answer.
The general tooling (``uplc.tools.eval``, ``uplc.tools.unflatten`` without a
ledger language, ``Machine.eval`` with its default scope check) may be
stricter or looser. Each test checks both sides. If the ledger side changes,
that is a consensus bug. If the tooling side changes, ``docs/divergences.md``
must change with it.

Haskell references:

* ``UntypedPlutusCore.Check.Scope.checkScope``: descends only into ``Var``,
  ``LamAbs``, ``Apply``, ``Force`` and ``Delay``; a failure is
  ``DeBruijnError (FreeIndex i)`` (plutus-ledger-api Common/Eval.hs:131).
* ``OpenTermEvaluatedMachineError`` when the machine reaches a free variable
  that ``checkScope`` did not see (Cek/Internal.hs:1085).
* cborg's ``decodeBytes`` under ``scriptCBORDecoder``: an indefinite-length
  outer bytestring is ``CBORDeserialiseError (DeserialiseFailureInfo
  {dfOffset = 0, dfReason = ExpectedBytes})`` in every language. This answer
  was taken from plutus-ledger-api 1.71.0.0 itself (see
  ``tests/test_ledger_api_eval.py::_CBOR_LAYER_HASKELL``).
"""

from __future__ import annotations

import cbor2
import pytest

from uplc.ast import (
    BuiltinInteger,
    BuiltinUnit,
    Case,
    Constr,
    Delay,
    Program,
    Variable,
)
from uplc.cost_model import Budget, default_cost_model_params_for_variant
from uplc.evaluation_exception import CekOutOfExError, OpenTermEvaluatedMachineError
from uplc.flat_decoder import FreeVariableError
from uplc.transformer.unique_variables import (
    FreeVariableError as NamedFreeVariableError,
)
from uplc.flat_encoder import encode_program
from uplc.ledger_api.eval import (
    CekError,
    DeBruijnError,
    FreeIndex,
    VerboseMode,
    evaluate_script_counting,
    evaluate_script_restricting,
)
from uplc.ledger_api.evaluation_context import mk_evaluation_context
from uplc.ledger_api.param_name import param_names
from uplc.ledger_api.serialised_script import (
    CBORDeserialiseError,
    RemainderError,
    deserialise_script,
)
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL
from uplc.semantics import BuiltinSemanticsVariant as V
from uplc.tools import eval as tools_eval
from uplc.tools import unflatten

PLC_110 = (1, 1, 0)
PV = 10
ENORMOUS = Budget(2**63 - 1, 2**63 - 1)
EXPECTED_BYTES = (
    "CBORDeserialiseError (DeserialiseFailureInfo {dfOffset = 0, "
    "dfReason = ExpectedBytes})"
)


def _ctx(ll):
    params = default_cost_model_params_for_variant(V.E if ll is LL.PlutusV3 else V.B)
    ctx, _warnings = mk_evaluation_context(ll, [params[n] for n in param_names(ll)])
    return ctx


def _script(term, version=PLC_110) -> bytes:
    """``serialiseUPLC`` of a de Bruijn term (``Variable.name`` is the index)."""
    return cbor2.dumps(encode_program(Program(version, term), named=False))


def _both_modes(ll, serialised):
    """The ledger's verdicts in restricting and counting mode, with their logs."""
    script = deserialise_script(ll, PV, serialised)
    ctx = _ctx(ll)
    restricting = evaluate_script_restricting(
        ll, PV, VerboseMode.Quiet, ctx, ENORMOUS, script, []
    )
    counting = evaluate_script_counting(ll, PV, VerboseMode.Quiet, ctx, script, [])
    return restricting, counting


# --- entry 1: the scope check ------------------------------------------------------


def test_scope_check_skips_case_branches_on_the_ledger_path() -> None:
    """``checkScope`` does not look into ``case``: an untaken free branch evaluates."""
    term = Case(Constr(0, []), [BuiltinUnit(), Variable("5")])
    for logs, result in _both_modes(LL.PlutusV3, _script(term)):
        assert isinstance(result, Budget), result
        assert result.cpu > 0 and logs == []
    # The tooling rejects the same program before evaluation, with zero cost.
    res = tools_eval(
        Program(PLC_110, Case(Constr(0, []), [BuiltinUnit(), Variable("y")]))
    )
    assert isinstance(res.result, NamedFreeVariableError), res.result
    assert res.cost == Budget(0, 0)


def test_scope_check_skips_constr_fields_on_the_ledger_path() -> None:
    """A free ``constr`` field passes ``checkScope`` and fails in the machine."""
    serialised = _script(Constr(0, [Variable("3")]))
    for logs, result in _both_modes(LL.PlutusV3, serialised):
        assert isinstance(result, CekError), result
        assert isinstance(result.exception, OpenTermEvaluatedMachineError)
        assert result.show() == (
            "CekError An error has occurred:\n"
            "Cannot evaluate an open term\n"
            "Caused by: i!3"
        )
        assert logs == []
    # The machine ran: a budget below the startup cost runs out before it gets there.
    _logs, result = evaluate_script_restricting(
        LL.PlutusV3,
        PV,
        VerboseMode.Quiet,
        _ctx(LL.PlutusV3),
        Budget(1, 1),
        deserialise_script(LL.PlutusV3, PV, serialised),
        [],
    )
    assert isinstance(result, CekError) and isinstance(
        result.exception, CekOutOfExError
    ), result
    # The tooling rejects the same program before evaluation, with zero cost.
    res = tools_eval(Program(PLC_110, Constr(0, [Variable("y")])))
    assert isinstance(res.result, NamedFreeVariableError), res.result
    assert res.cost == Budget(0, 0)


def test_scope_check_under_delay_reports_the_index() -> None:
    """A free variable ``checkScope`` sees is ``DeBruijnError (FreeIndex i)``, before evaluation."""
    for logs, result in _both_modes(LL.PlutusV3, _script(Delay(Variable("1")))):
        assert isinstance(result, DeBruijnError), result
        assert result.error == FreeIndex(1)
        assert result.show() == "DeBruijnError (FreeIndex 1)"
        assert logs == []
    # ``checkScope`` runs before the machine: no budget is needed to reach it.
    _logs, result = evaluate_script_restricting(
        LL.PlutusV3,
        PV,
        VerboseMode.Quiet,
        _ctx(LL.PlutusV3),
        Budget(1, 1),
        deserialise_script(LL.PlutusV3, PV, _script(Delay(Variable("1")))),
        [],
    )
    assert isinstance(result, DeBruijnError), result


def test_free_index_decodes_on_the_ledger_path() -> None:
    """``deserialiseScript`` decodes an unbound index (the failure is phase 2); ``unflatten`` does not."""
    serialised = _script(Delay(Variable("1")))
    deserialise_script(LL.PlutusV3, PV, serialised)
    with pytest.raises(FreeVariableError):
        unflatten(serialised)
    with pytest.raises(FreeVariableError):
        unflatten(serialised, strict=True)


# --- entry 2: the CBOR layer -------------------------------------------------------

_UNIT_FLAT = encode_program(Program(PLC_110, BuiltinUnit()), named=False)
#: ``5f 4n <flat> ff``: the flat program in one indefinite-length chunk.
_INDEFINITE = bytes([0x5F, 0x40 | len(_UNIT_FLAT)]) + _UNIT_FLAT + b"\xff"


@pytest.mark.parametrize("ll", list(LL)[:3])
def test_indefinite_outer_bytestring_rejected_on_the_ledger_path(ll) -> None:
    """cborg's ``decodeBytes`` rejects ``TkBytesBegin``: phase 1, offset 0, ``ExpectedBytes``."""
    with pytest.raises(CBORDeserialiseError) as exc:
        deserialise_script(ll, PV, _INDEFINITE)
    assert exc.value.show() == EXPECTED_BYTES
    # unflatten with a ledger language is the ledger path.
    with pytest.raises(CBORDeserialiseError) as exc:
        unflatten(_INDEFINITE, ledger_language=ll, protocol_version=PV)
    assert exc.value.show() == EXPECTED_BYTES


def test_indefinite_outer_bytestring_accepted_by_non_strict_unflatten() -> None:
    """The tooling's ``cbor2.loads`` joins the chunks: looser than Haskell (entry 2)."""
    assert unflatten(_INDEFINITE) == Program(PLC_110, BuiltinUnit())
    with pytest.raises(CBORDeserialiseError) as exc:
        unflatten(_INDEFINITE, strict=True)
    assert exc.value.show() == EXPECTED_BYTES


def test_non_strict_unflatten_ignores_a_v3_remainder() -> None:
    """``RemainderError`` from PlutusV3 on; the non-strict tooling ignores the bytes."""
    serialised = _script(BuiltinUnit()) + b"\x00"
    with pytest.raises(RemainderError):
        deserialise_script(LL.PlutusV3, PV, serialised)
    assert unflatten(serialised) == Program(PLC_110, BuiltinUnit())


# --- entry 3: strict unflatten ------------------------------------------------------


def test_strict_unflatten_rejects_a_v1_remainder() -> None:
    """PlutusV1 and PlutusV2 allow bytes after the script; strict ``unflatten`` does not."""
    serialised = _script(BuiltinInteger(1), version=(1, 0, 0)) + b"\x00"
    for ll in (LL.PlutusV1, LL.PlutusV2):
        deserialise_script(ll, PV, serialised)
    with pytest.raises(RemainderError):
        unflatten(serialised, strict=True)
