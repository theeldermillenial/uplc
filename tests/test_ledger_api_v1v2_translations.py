"""uplc.ledger_api V1/V2 ``TxInfo`` against cardano-ledger's ``translations.cbor`` goldens.

The goldens (Babbage and Conway, cardano-ledger ``8af7a3a``, copied under
``tests/cardano_ledger_sources/8af7a3a``) hold the ``TxInfo`` values the
Haskell ledger's translation produced, in their Generic ``Serialise``
encoding. ``tests/translation_instance.py`` decodes every PV1 and PV2 result
strictly into uplc's types.

Evidence:

* **shape (Haskell values)**: every V1/V2 result decodes with exact arities
  and known constructor indices, and the file is consumed to its last byte;
* **round trip (ours)**: ``from_data(to_data(x)) == x``, also through the
  ``Data`` CBOR encoding;
* **ToData (Haskell answers, pending)**: ``serialiseData (toBuiltinData
  txInfo)`` from the ledger oracle (``tests/oracle/record_ledger_api_v1v2.py``)
  equals ``encode_data(x.to_data())`` byte for byte. Skips until
  ``tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`` is recorded.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from uplc.data_codec import decode_data, encode_data
from uplc.ledger_api import v1, v2

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from translation_instance import GOLDENS, read_golden  # noqa: E402

#: SHA-256 of the copied goldens, as at cardano-ledger 8af7a3a.
PINNED = {
    "babbage": "4b1dcd226499ca7466d27f64ccca5f0888a2b3eb542a13c744993127f546216b",
    "conway": "38b88a3973872bb6890e24304d641ceb075c4fa364651473defec9a7b062a2de",
}

#: How many instances of each ``VersionedTxInfo`` constructor each golden holds.
COUNTS = {
    "babbage": {"PV1": 47, "PV2": 53},
    "conway": {"PV1": 40, "PV2": 34, "PV3": 26},
}

INSTANCES = {era: read_golden(era) for era in GOLDENS}
V1V2 = [
    pytest.param(inst, id=f"{inst.era}/{inst.index}/{inst.version}")
    for era in INSTANCES
    for inst in INSTANCES[era]
    if inst.version in ("PV1", "PV2")
]

GOLDEN_PATH = HERE / "golden" / "ledger_api_v1v2_1.71.0.0.golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text()) if GOLDEN_PATH.exists() else None
needs_golden = pytest.mark.skipif(
    GOLDEN is None,
    reason="ledger_api_v1v2_1.71.0.0.golden.json is not recorded yet (needs the "
    "plutus.tx_info_to_data ledger-oracle operation, see "
    "tests/oracle/record_ledger_api_v1v2.py)",
)


def _type(version: str):
    return v1.TxInfo if version == "PV1" else v2.TxInfo


@pytest.mark.parametrize("era", sorted(GOLDENS))
def test_golden_is_pinned(era):
    assert hashlib.sha256(GOLDENS[era].read_bytes()).hexdigest() == PINNED[era]


@pytest.mark.parametrize("era", sorted(GOLDENS))
def test_every_instance_is_read(era):
    assert Counter(i.version for i in INSTANCES[era]) == COUNTS[era]


@pytest.mark.parametrize("inst", V1V2)
def test_decoded_to_the_version_type(inst):
    assert type(inst.tx_info) is _type(inst.version)


@pytest.mark.parametrize("inst", V1V2)
def test_to_data_from_data_round_trip(inst):
    T = _type(inst.version)
    d = inst.tx_info.to_data()
    assert T.from_data(d) == inst.tx_info
    assert T.from_data(decode_data(encode_data(d))) == inst.tx_info


@pytest.mark.parametrize("inst", V1V2)
def test_other_version_does_not_parse(inst):
    # A V1 TxInfo has ten fields and V2's second field is a list of V2
    # TxInInfo, so neither parses as the other.
    other = v2.TxInfo if inst.version == "PV1" else v1.TxInfo
    assert other.from_data(inst.tx_info.to_data()) is None


def _classes(x, seen: Counter) -> None:
    stack = [x]
    while stack:
        o = stack.pop()
        if isinstance(o, (tuple, list)):
            stack.extend(o)
        elif isinstance(o, v1.Map):
            seen["ledger_api.Map"] += 1
            stack.extend(o.un_map)
        elif dataclasses.is_dataclass(o) and not isinstance(o, type):
            seen[type(o).__module__.rsplit(".", 2)[-2] + "." + type(o).__name__] += 1
            stack.extend(getattr(o, f.name) for f in dataclasses.fields(o))
        elif o is None:
            seen["Nothing"] += 1


def test_goldens_exercise_the_v1v2_shapes():
    """The goldens reach every ledger-API class except the ones listed.

    The goldens' redeemers are all ``Spending`` and no ``StakingPtr`` appears:
    those constructors are checked only by the ``from_data`` unit tests and
    the pending oracle cases.
    """
    seen: Counter = Counter()
    for era in INSTANCES:
        for inst in INSTANCES[era]:
            if inst.version in ("PV1", "PV2"):
                _classes(inst.tx_info, seen)
    expected = set()
    for mod in (v1, v2):
        for name in mod.__all__:
            obj = getattr(mod, name)
            if isinstance(obj, type) and dataclasses.is_dataclass(obj):
                expected.add(obj.__module__.rsplit(".", 2)[-2] + "." + obj.__name__)
    not_in_goldens = {
        "v1.Minting",
        "v1.Rewarding",
        "v1.Certifying",
        "v1.StakingPtr",
        "v1.ScriptContext",
        "v2.ScriptContext",
        "v1.RedeemerHash",
        # V3 only (the V3 fee, withdrawals and deposits).
        "v1.Lovelace",
    }
    missing = sorted(expected - set(seen) - not_in_goldens)
    assert missing == []
    assert seen["Nothing"] > 0
    # The list above is exact: a golden that starts reaching one of them
    # should move it out.
    assert sorted(not_in_goldens & set(seen)) == []


@needs_golden
@pytest.mark.parametrize("inst", V1V2)
def test_to_data_matches_haskell(inst):
    answer = GOLDEN["tx_info"][f"{inst.era}/{inst.index}"]["answer"]
    assert answer["ok"] is True
    assert answer["version"] == inst.version
    assert encode_data(inst.tx_info.to_data()).hex() == answer["data"]
