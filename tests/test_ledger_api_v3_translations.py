"""uplc.ledger_api V3 ``TxInfo`` against cardano-ledger's Conway ``translations.cbor`` golden.

The Conway golden (cardano-ledger ``8af7a3a``, copied under
``tests/cardano_ledger_sources/8af7a3a``) holds 26 ``TxInfoPV3`` results: the
V3 ``TxInfo`` values the Haskell ledger's translation produced, in their
Generic ``Serialise`` encoding. ``tests/translation_instance.py`` decodes each
strictly into ``uplc.ledger_api.v3``.

Evidence:

* **shape (Haskell values)**: every PV3 result decodes with exact arities and
  known constructor indices, and the file is consumed to its last byte;
* **ToData (Haskell answers)**: ``serialiseData (toBuiltinData txInfo)`` from
  the ledger oracle (``plutus.tx_info_to_data``, recorded in
  ``tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`` with the other
  versions) equals ``encode_data(x.to_data())`` byte for byte;
* **round trip (ours)**: ``from_data(to_data(x)) == x``, also through the
  ``Data`` CBOR encoding, and the oracle's bytes decode back to ``x``.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from uplc.data_codec import decode_data, encode_data
from uplc.ledger_api import v1, v2, v3
from uplc.ledger_api.assoc_map import Map
from uplc.ledger_api.ratio import Rational

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from translation_instance import read_golden  # noqa: E402

PV3 = [i for i in read_golden("conway") if i.version == "PV3"]
CASES = [pytest.param(i, id=f"conway/{i.index}") for i in PV3]

GOLDEN = json.loads(
    (HERE / "golden" / "ledger_api_v1v2_1.71.0.0.golden.json").read_text()
)


def test_every_pv3_instance_is_read():
    assert len(PV3) == 26
    assert all(type(i.tx_info) is v3.TxInfo for i in PV3)


@pytest.mark.parametrize("inst", CASES)
def test_to_data_matches_haskell(inst):
    answer = GOLDEN["tx_info"][f"conway/{inst.index}"]["answer"]
    assert answer["ok"] is True
    assert answer["version"] == "PV3"
    assert encode_data(inst.tx_info.to_data()).hex() == answer["data"]


@pytest.mark.parametrize("inst", CASES)
def test_haskell_bytes_decode_to_the_golden_value(inst):
    answer = GOLDEN["tx_info"][f"conway/{inst.index}"]["answer"]
    assert v3.TxInfo.from_data(decode_data(bytes.fromhex(answer["data"]))) == (
        inst.tx_info
    )


@pytest.mark.parametrize("inst", CASES)
def test_to_data_from_data_round_trip(inst):
    d = inst.tx_info.to_data()
    assert v3.TxInfo.from_data(d) == inst.tx_info
    assert v3.TxInfo.from_data(decode_data(encode_data(d))) == inst.tx_info


@pytest.mark.parametrize("inst", CASES)
def test_older_versions_do_not_parse(inst):
    d = inst.tx_info.to_data()
    assert v1.TxInfo.from_data(d) is None
    assert v2.TxInfo.from_data(d) is None


def _classes(x, seen: Counter) -> None:
    stack = [x]
    while stack:
        o = stack.pop()
        if isinstance(o, (tuple, list)):
            stack.extend(o)
        elif isinstance(o, Map):
            stack.extend(o.un_map)
        elif dataclasses.is_dataclass(o) and not isinstance(o, type):
            seen[type(o).__name__] += 1
            stack.extend(getattr(o, f.name) for f in dataclasses.fields(o))


def test_goldens_exercise_the_v3_shapes():
    """The PV3 goldens reach every V3 class except the ones listed.

    Their redeemers are all ``Spending``; ``ScriptInfo`` and ``ScriptContext``
    are not part of a ``TxInfo``, and no ``TxInfo`` field holds a
    ``Committee``. Those are covered by the oracle cases of
    ``tests/oracle/ledger_api_v3_cases.py`` only.
    """
    seen: Counter = Counter()
    for inst in PV3:
        _classes(inst.tx_info, seen)
    names = {
        n
        for n in v3.contexts.__all__ + v3.tx.__all__ + v3.mint_value.__all__
        if dataclasses.is_dataclass(getattr(v3, n))
    }
    not_in_goldens = {
        "Minting",
        "Rewarding",
        "Certifying",
        "Voting",
        "Proposing",
        "MintingScript",
        "SpendingScript",
        "RewardingScript",
        "CertifyingScript",
        "VotingScript",
        "ProposingScript",
        "ScriptContext",
        "Committee",
        "TxCertUpdateDRep",
    }
    assert sorted(names - set(seen) - not_in_goldens) == []
    assert sorted(not_in_goldens & set(seen)) == []
    assert seen[Rational.__name__] > 0
