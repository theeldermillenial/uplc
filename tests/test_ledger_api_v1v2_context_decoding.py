"""Port of plutus-ledger-api 1.71.0.0's ``test/Spec/ContextDecoding.hs``.

``test/Spec/v1-context-data`` (copied, with ``ContextDecoding.hs``, under
``tests/plutus_sources/1.71.0.0/plutus-ledger-api/test/Spec/``) is a
``Serialise``-encoded ``Data`` of a V1 ``ScriptContext``. Haskell asserts that
``fromBuiltinData`` parses it as a V1 context and gives ``Nothing``, without
throwing, for V2 and V3. This port adds the reverse direction: ``toData`` of
the parsed V1 context re-encodes to the file's bytes exactly.

The V3 assertion waits for ``uplc.ledger_api.v3`` (M7.5.9b).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from uplc.data_codec import decode_data, encode_data
from uplc.ledger_api import v1, v2

SPEC = (
    Path(__file__).resolve().parent
    / "plutus_sources/1.71.0.0/plutus-ledger-api/test/Spec"
)
V1_CONTEXT_DATA = SPEC / "v1-context-data"

#: SHA-256 of the copied files, as at plutus tag 1.71.0.0 (commit 261766ad).
PINNED = {
    "v1-context-data": "88018c34722c6d1bf6efa4aed1ce1b439f25224c04af3ddeb1940100ee6ab8b4",
}


def _data():
    return decode_data(V1_CONTEXT_DATA.read_bytes())


def test_haskell_test_is_the_one_ported():
    src = (SPEC / "ContextDecoding.hs").read_text()
    assert 'BSL.readFile "test/Spec/v1-context-data"' in src
    assert "isJust $ fromBuiltinData @V1.ScriptContext" in src
    assert "isNothing $ fromBuiltinData @V2.ScriptContext" in src
    assert "isNothing $ fromBuiltinData @V3.ScriptContext" in src


def test_v1_context_data_is_pinned():
    digest = hashlib.sha256(V1_CONTEXT_DATA.read_bytes()).hexdigest()
    assert digest == PINNED["v1-context-data"]


def test_parses_as_v1_context():
    ctx = v1.ScriptContext.from_data(_data())
    assert isinstance(ctx, v1.ScriptContext)
    assert isinstance(ctx.script_context_purpose, v1.Spending)


def test_does_not_parse_as_v2_context():
    # "these should return Nothing and not throw"
    assert v2.ScriptContext.from_data(_data()) is None


@pytest.mark.skip(
    reason="uplc.ledger_api.v3 is M7.5.9b; ContextDecoding.hs's V3 assertion waits for it"
)
def test_does_not_parse_as_v3_context():
    raise AssertionError("unreachable")


def test_to_data_reencodes_byte_identical():
    raw = V1_CONTEXT_DATA.read_bytes()
    ctx = v1.ScriptContext.from_data(decode_data(raw))
    assert ctx is not None
    assert encode_data(ctx.to_data()) == raw
    assert ctx.to_data() == decode_data(raw)
