"""Record ``tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`` from the vibe-node ledger oracle.

The two operations below are vibe-node's ``infra/ledger-oracle`` ``plutus.*``
operations (cardano-node 11.2.4's library set: plutus-ledger-api 1.71.0.0,
cardano-ledger at the node's pins, serialise). The golden was recorded with
the pinned image ``sha256:04ad95cf9927c106081debb205aef13eafb5d07d161f9b4778f1af704d723f85``
(vibe-node's wave-E3 pin); the image ID is stored in the golden.

Each golden entry keeps the oracle's answer and the SHA-256 of its request
(``json.dumps(case, sort_keys=True)``), not the request itself: the requests
are rebuilt from the cases, which come from the SHA-256-pinned cardano-ledger
goldens, and ``tests/test_ledger_api_v1v2_golden.py`` checks that every
recorded hash still matches its case.

Protocol: JSON lines on the oracle's stdin/stdout, one answer per request,
each echoing ``id``.

``{"id", "op": "plutus.tx_info_to_data", "tx_info": "<hex>"}``
    ``tx_info`` is a ``VersionedTxInfo`` in its ``Codec.Serialise`` encoding,
    exactly the ``tiResult`` field of cardano-ledger's ``translations.cbor``
    goldens. The oracle decodes it with ``Codec.Serialise.deserialiseOrFail``
    using the Generic ``Serialise`` instances listed in cardano-ledger's
    ``Test.Cardano.Ledger.Alonzo.Translation.TranslationInstance`` (the same
    empty ``instance Serialise PV1.TxInfo`` ... lines; the oracle may declare
    them itself rather than link the ledger test library), then answers
    ``{"id", "ok": true, "version": "PV1" | "PV2" | "PV3" | "PV4", "data":
    hex (serialiseData (toBuiltinData txInfo))}``, ``txInfo`` being the
    payload of the ``TxInfoPV<n>`` constructor (``serialiseData`` is
    ``PlutusTx.Builtins.serialiseData``, i.e. plutus-core's ``Data``
    ``Serialise`` encoding). If the bytes do not decode: ``{"id", "ok":
    false, "error": show err}``.

``{"id", "op": "plutus.ledger_api_from_data", "type": T, "data": "<hex>"}``
    ``data`` is a plutus-core ``Data`` in its CBOR encoding (decode with
    ``Codec.Serialise.deserialise``); ``T`` is one of ``V1.ScriptContext``,
    ``V2.ScriptContext``, ``V3.ScriptContext``, ``V1.TxInfo``, ``V2.TxInfo``
    (the ``PlutusLedgerApi.V<n>`` types). The oracle runs ``fromBuiltinData
    @T (BuiltinData d)`` and answers ``{"id", "ok": true, "parsed": false}``
    for ``Nothing`` or ``{"id", "ok": true, "parsed": true, "data": hex
    (serialiseData (toBuiltinData x))}`` for ``Just x``.

On an oracle-level failure the oracle's usual ``error_text`` answer applies.

Usage::

    python tests/oracle/record_ledger_api_v1v2.py write <dir>      # <dir>/requests.jsonl
    docker run --rm -i <ledger-oracle image> serve < <dir>/requests.jsonl > <dir>/answers.jsonl
    python tests/oracle/record_ledger_api_v1v2.py record <dir> [<image id>]
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ledger_api_v1v2_cases import from_data_cases, tx_info_cases  # noqa: E402

GOLDEN = (
    Path(__file__).parent.parent / "golden" / "ledger_api_v1v2_1.71.0.0.golden.json"
)

_OPS = (
    ("plutus.tx_info_to_data", "tx_info", tx_info_cases),
    ("plutus.ledger_api_from_data", "from_data", from_data_cases),
)


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "requests.jsonl", "w") as f:
        for op, group, cases in _OPS:
            for name, case in cases().items():
                req = {k: v for k, v in case.items() if k != "version"}
                f.write(json.dumps({"id": f"{group}/{name}", "op": op, **req}) + "\n")


def request_sha256(case: dict) -> str:
    """The SHA-256 of a case's request, as the golden stores it."""
    return hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()


def record(root: Path, image: str | None = None) -> None:
    answers = {}
    for line in (root / "answers.jsonl").read_text().splitlines():
        a = json.loads(line)
        if a.get("error_text") is not None:
            raise SystemExit(
                f"the oracle could not answer {a['id']}: {a['error_text']}"
            )
        answers[a.pop("id")] = a
    golden: dict = {"oracle": "vibe-node ledger-oracle (cardano-node 11.2.4 libraries)"}
    if image is not None:
        golden["oracle_image"] = image
    for _op, group, cases in _OPS:
        golden[group] = {}
        for name, case in cases().items():
            golden[group][name] = {
                "request_sha256": request_sha256(case),
                "answer": answers[f"{group}/{name}"],
            }
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    if cmd == "write":
        write(d)
    else:
        record(d, *sys.argv[3:4])
