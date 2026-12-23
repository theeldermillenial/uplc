"""uplc.ledger_api against plutus-ledger-api 1.71.0.0 (the cardano-node 11.2.4 ledger oracle).

Reads ``tests/golden/ledger_api_1.71.0.0.golden.json`` (recorded by
``tests/oracle/record_ledger_api.py``; see there for the oracle operations).
Until it is recorded every test here skips.

What is compared:

* ``deserialise_script``: the verdict, and ``show``/``pretty`` of the
  ``ScriptDecodeError`` exactly, except a flat failure: Haskell's text there
  is ``show`` of a flat ``DecodeException``, which holds memory addresses, so
  only its constructor, offset and that it contains uplc's message are
  compared;
* ``mk_evaluation_context``: the warnings' ``pretty`` texts, or the error;
* ``evaluate_script``: the logs, the budget and ``show`` of the
  ``EvaluationError``, exactly.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from uplc.cost_model import Budget, CostModelApplyError
from uplc.ledger_api.eval import (
    VerboseMode,
    evaluate_script_counting,
    evaluate_script_restricting,
)
from uplc.ledger_api.evaluation_context import mk_evaluation_context
from uplc.ledger_api.serialised_script import (
    CBORDeserialiseError,
    OtherReason,
    ScriptDecodeError,
    deserialise_script,
)
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL
from uplc.tools import unflatten

sys.path.insert(0, str(Path(__file__).parent / "oracle"))
from ledger_api_cases import CONTEXTS, DESERIALISE, EVALUATE  # noqa: E402

GOLDEN_PATH = Path(__file__).parent / "golden" / "ledger_api_1.71.0.0.golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text()) if GOLDEN_PATH.exists() else None

pytestmark = pytest.mark.skipif(
    GOLDEN is None,
    reason="ledger_api_1.71.0.0.golden.json is not recorded yet (needs the plutus.* "
    "ledger-oracle operations, see tests/oracle/record_ledger_api.py)",
)

_FLAT = re.compile(r"\A(NotEnoughSpace|TooMuchSpace|BadEncoding|BadOp) ")


def _golden(group: str, name: str, case: dict) -> dict:
    entry = GOLDEN[group][name]
    assert entry["request"] == case, f"{group}/{name} changed since it was recorded"
    return entry["answer"]


def _data(hexes):
    from uplc.ast import data_from_cbor

    return [data_from_cbor(bytes.fromhex(h)) for h in hexes]


@pytest.mark.parametrize("name", sorted(DESERIALISE))
def test_deserialise_script(name: str) -> None:
    case = DESERIALISE[name]
    answer = _golden("deserialise", name, case)
    try:
        s = deserialise_script(LL[case["ll"]], case["pv"], bytes.fromhex(case["hex"]))
    except ScriptDecodeError as e:
        assert not answer["ok"], f"Haskell accepts; uplc: {e.show()}"
        expected = answer["show"]
        if isinstance(e, CBORDeserialiseError) and isinstance(
            e.info.reason, OtherReason
        ):
            m = re.search(r"dfReason = OtherReason (\".*\")\}\)\Z", expected)
            assert m, expected
            haskell_reason = json.loads(m.group(1))
            if _FLAT.match(haskell_reason):
                assert f"dfOffset = {e.info.offset}," in expected
                assert e.info.reason.message in haskell_reason
                return
        assert e.show() == expected
        assert str(e) == answer["pretty"]
        return
    assert answer["ok"], f"Haskell rejects ({answer['show']}); uplc accepts"
    assert list(s.program.version) == answer["plc_version"]


@pytest.mark.parametrize("name", sorted(CONTEXTS))
def test_mk_evaluation_context(name: str) -> None:
    case = CONTEXTS[name]
    answer = _golden("contexts", name, case)
    try:
        _ctx, warnings = mk_evaluation_context(LL[case["ll"]], case["params"])
    except CostModelApplyError as e:
        assert not answer["ok"], f"Haskell accepts; uplc: {e}"
        assert e.show() == answer["show"]
        assert str(e) == answer["pretty"]
        return
    assert answer["ok"], f"Haskell rejects ({answer['show']}); uplc accepts"
    assert [str(w) for w in warnings] == answer["warnings"]


@pytest.mark.parametrize("name", sorted(EVALUATE))
def test_evaluate_script(name: str) -> None:
    case = EVALUATE[name]
    answer = _golden("evaluate", name, case)
    ll = LL[case["ll"]]
    pv = case["pv"]
    try:
        script = deserialise_script(ll, pv, bytes.fromhex(case["hex"]))
    except ScriptDecodeError as e:
        assert not answer["decoded"]
        assert e.show() == answer["decode_show"]
        return
    assert answer["decoded"]
    ctx, _ = mk_evaluation_context(ll, case["params"])
    verbose = VerboseMode.Verbose if case["verbose"] else VerboseMode.Quiet
    args = _data(case["args"])
    if case["budget"] is None:
        logs, res = evaluate_script_counting(ll, pv, verbose, ctx, script, args)
    else:
        budget = Budget(*case["budget"])
        logs, res = evaluate_script_restricting(
            ll, pv, verbose, ctx, budget, script, args
        )
    assert logs == answer["logs"]
    if isinstance(res, Budget):
        assert answer["ok"], f"Haskell fails with {answer['show']}"
        assert [res.cpu, res.memory] == answer["budget"]
    else:
        assert not answer["ok"], f"Haskell succeeds; uplc: {res.show()}"
        assert res.show() == answer["show"]


def test_unflatten_agrees_with_deserialise_script() -> None:
    """``unflatten(ledger_language=, protocol_version=)`` is the same decoder."""
    for case in DESERIALISE.values():
        data = bytes.fromhex(case["hex"])
        try:
            expected = deserialise_script(LL[case["ll"]], case["pv"], data).program
        except ScriptDecodeError as e:
            with pytest.raises(type(e)):
                unflatten(
                    data, ledger_language=LL[case["ll"]], protocol_version=case["pv"]
                )
            continue
        got = unflatten(
            data, ledger_language=LL[case["ll"]], protocol_version=case["pv"]
        )
        assert got.dumps() == expected.dumps()
