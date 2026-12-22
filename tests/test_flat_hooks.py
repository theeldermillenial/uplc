# Ported from SteelSwap/vibe-node (#183,
# packages/vibe-cardano/tests/plutus/core/test_flat_hooks.py@0bd9fdc);
# released under the MIT licence by the copyright holder for inclusion in uplc.
"""The flat decoder's check hooks, depth safety, encode refusals and ledger checks.

The hooks are ``decodeTerm``'s ``constantPred``/``builtinPred``/``constrPred``
(``UntypedPlutusCore.Core.Instance.Flat``). What matters here is *when* each
one runs and what it is given:

* ``constantPred`` sees the decoded constant type before its value is read;
* ``builtinPred`` sees the decoded builtin;
* ``constrPred`` sees the number of fields, after the fields are decoded.

``unflatten(..., ledger_language=, protocol_version=)`` wires them up as
``PlutusLedgerApi.Common.SerialisedScript.deserialiseScript`` does.
"""

from __future__ import annotations

import cbor2
import pytest

from uplc.ast import (
    BuiltInFun,
    BuiltinInteger,
    BuiltinList,
    BuiltinString,
    BuiltIn,
    Delay,
    Error,
    PlutusInteger,
    PlutusList,
    Program,
    Variable,
)
from uplc.flat_decoder import FlatDecodeError, FreeVariableError, decode_program
from uplc.flat_encoder import FlatEncodeError, encode_program
from uplc.ledger_api.versions import PlutusLedgerLanguage
from uplc.tools import ScriptDecodeError, dumps, flatten, parse, unflatten
from uplc.universe import DefaultUni, uni_list


def _flat(text: str) -> bytes:
    return encode_program(parse(text))


def test_constant_hook_sees_type_and_can_reject() -> None:
    seen = []

    def hook(uni):
        seen.append(uni)
        return "too big" if uni == uni_list(DefaultUni.Integer) else None

    decode_program(_flat("(program 1.1.0 (con integer 1))"), check_constant=hook)
    assert seen == [DefaultUni.Integer]
    with pytest.raises(FlatDecodeError, match="too big"):
        decode_program(
            _flat("(program 1.1.0 (con (list integer) [1]))"), check_constant=hook
        )


def test_constant_hook_runs_before_the_value_is_read() -> None:
    """A rejected type stops decoding before its (here malformed) value."""
    raw = bytearray(_flat('(program 1.1.0 (con string "a"))'))
    raw[-3] = 0xFF  # make the UTF-8 payload invalid
    with pytest.raises(FlatDecodeError, match="invalid UTF-8"):
        decode_program(bytes(raw))
    with pytest.raises(FlatDecodeError, match="no strings"):
        decode_program(bytes(raw), check_constant=lambda u: "no strings")


def test_builtin_hook() -> None:
    raw = _flat("(program 1.1.0 (builtin addInteger))")
    assert decode_program(raw, check_builtin=lambda f: None).term == BuiltIn(
        BuiltInFun.AddInteger
    )
    with pytest.raises(FlatDecodeError, match="not available"):
        decode_program(raw, check_builtin=lambda f: f"{f.name} not available")


def test_constr_hook_sees_field_count() -> None:
    seen: list = []
    raw = _flat("(program 1.1.0 (constr 7 (constr 1) (error) (error)))")
    decode_program(raw, check_constr=lambda n: seen.append(n))
    assert seen == [0, 3]  # inner constr completes first
    with pytest.raises(FlatDecodeError, match="arity"):
        decode_program(raw, check_constr=lambda n: "arity" if n > 2 else None)


def test_free_variables() -> None:
    """``uplc`` names variables and rejects a free one; on chain it only fails at evaluation."""
    raw = bytes.fromhex("0101000011")  # (program 1.1.0 <de Bruijn index 1, unbound>)
    with pytest.raises(FreeVariableError):
        decode_program(raw)
    assert decode_program(raw, allow_free=True).term == Variable("free_1")


def test_deep_terms_encode_and_decode_without_recursion() -> None:
    term = Error()
    for _ in range(200_000):
        term = Delay(term)
    raw = encode_program(Program((1, 1, 0), term))
    back = decode_program(raw).term
    depth = 0
    while isinstance(back, Delay):
        back = back.term
        depth += 1
    assert depth == 200_000 and isinstance(back, Error)


def test_deep_data_constant_decodes_without_recursion() -> None:
    """``FlatViaSerialise`` runs ``deserialiseOrFail`` on the CBOR, which has no depth limit."""
    d = PlutusInteger(0)
    for _ in range(200_000):
        d = PlutusList([d])
    raw = encode_program(Program((1, 1, 0), d))
    assert decode_program(raw).term == d


def test_bls_constants_have_no_flat_encoding() -> None:
    """Haskell's ``encode`` raises for BLS12-381 elements (G1.hs and friends)."""
    program = parse(
        "(program 1.1.0 [(builtin bls12_381_G1_uncompress) (con bytestring #"
        + "c0"
        + "00" * 47
        + ")])"
    )
    from uplc.tools import eval as uplc_eval

    g1 = uplc_eval(program).result
    with pytest.raises(FlatEncodeError):
        encode_program(Program((1, 1, 0), g1))


def test_flatten_matches_haskell_bytes() -> None:
    """Checked against ``uplc convert`` of plutus 1.71.0.0."""
    cases = {
        "(program 1.1.0 (con value [(#01, [(#aa, 5), (#bb, -2)])]))": "0101004ea10101008101aa000a8101bb000301",
        "(program 1.1.0 (con (array integer) [1, 2]))": "0101004bf2081411",
        "(program 1.1.0 (con value []))": "0101004e81",
        "(program 1.1.0 (con (list value) []))": "0101004bd7a1",
        "(program 1.1.0 [(lam x (constr 1 x (con (list integer) []) (con (array bool) [True]))) (con data (Map [(I 1, I 2), (I 1, I 3)]))])": "01010032801800d2f5814bf28c4c0105a2010201030001",
    }
    for text, flat_hex in cases.items():
        program = parse(text)
        assert cbor2.loads(flatten(program)).hex() == flat_hex
        assert dumps(unflatten(flatten(program), strict=True)) == dumps(
            unflatten(cbor2.dumps(bytes.fromhex(flat_hex)))
        )


# --- deserialiseScript ---------------------------------------------------------


def _script(text: str) -> bytes:
    return flatten(parse(text))


def test_ledger_language_availability() -> None:
    raw = _script("(program 1.1.0 (con integer 1))")
    unflatten(raw, ledger_language=PlutusLedgerLanguage.PlutusV3, protocol_version=9)
    with pytest.raises(ScriptDecodeError) as e:
        unflatten(
            raw, ledger_language=PlutusLedgerLanguage.PlutusV3, protocol_version=8
        )
    assert e.value.kind == "LedgerLanguageNotAvailableError"


def test_builtin_availability_by_language_and_protocol_version() -> None:
    raw = _script("(program 1.0.0 (builtin serialiseData))")
    unflatten(raw, ledger_language=PlutusLedgerLanguage.PlutusV2, protocol_version=7)
    with pytest.raises(ScriptDecodeError) as e:
        unflatten(
            raw, ledger_language=PlutusLedgerLanguage.PlutusV1, protocol_version=10
        )
    assert e.value.kind == "CBORDeserialiseError"
    assert "SerialiseData" in str(e.value)  # Haskell `show fun`
    # Versions.hs makes batches 1-5 available to PlutusV1 and PlutusV2 from protocol version 11.
    unflatten(raw, ledger_language=PlutusLedgerLanguage.PlutusV1, protocol_version=11)


def test_remainder_after_the_script() -> None:
    raw = _script("(program 1.0.0 (con integer 1))") + b"\x00"
    for ll in (PlutusLedgerLanguage.PlutusV1, PlutusLedgerLanguage.PlutusV2):
        unflatten(raw, ledger_language=ll, protocol_version=10)
    with pytest.raises(ScriptDecodeError) as e:
        unflatten(
            raw, ledger_language=PlutusLedgerLanguage.PlutusV3, protocol_version=10
        )
    assert e.value.kind == "RemainderError"
    with pytest.raises(ValueError):
        unflatten(raw, strict=True)
    assert isinstance(unflatten(raw).term, BuiltinInteger)


def test_constr_needs_1_1_0() -> None:
    raw = cbor2.dumps(bytes.fromhex("01000080001001"))  # (program 1.0.0 (constr 0))
    with pytest.raises(FlatDecodeError):
        unflatten(raw)
