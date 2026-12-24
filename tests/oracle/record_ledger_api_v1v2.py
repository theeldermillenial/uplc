"""Record ``tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`` from the vibe-node ledger oracle.

NOT RECORDED YET: the two operations below are to be added to vibe-node's
``infra/ledger-oracle`` (cardano-node 11.2.4's library set: plutus-ledger-api
1.71.0.0, cardano-ledger at the node's pins, serialise). Until the golden
exists, the tests that read it in ``tests/test_ledger_api_v1v2_*.py`` skip
with this file named in the reason.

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
    python tests/oracle/record_ledger_api_v1v2.py record <dir>
"""

from __future__ import annotations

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


def record(root: Path) -> None:
    answers = {}
    for line in (root / "answers.jsonl").read_text().splitlines():
        a = json.loads(line)
        if a.get("error_text") is not None:
            raise SystemExit(
                f"the oracle could not answer {a['id']}: {a['error_text']}"
            )
        answers[a.pop("id")] = a
    golden: dict = {"oracle": "vibe-node ledger-oracle (cardano-node 11.2.4 libraries)"}
    for _op, group, cases in _OPS:
        golden[group] = {}
        for name, case in cases().items():
            golden[group][name] = {
                "request": case,
                "answer": answers[f"{group}/{name}"],
            }
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](d)
