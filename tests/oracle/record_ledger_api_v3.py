"""Record ``tests/golden/ledger_api_v3_1.71.0.0.golden.json`` from the vibe-node ledger oracle.

The operation is vibe-node's ``infra/ledger-oracle`` ``plutus.ledger_api_from_data``
(cardano-node 11.2.4's library set: plutus-ledger-api 1.71.0.0), described in
``record_ledger_api_v1v2.py``. The golden was recorded with the pinned image
``sha256:04ad95cf9927c106081debb205aef13eafb5d07d161f9b4778f1af704d723f85``
(vibe-node's wave-E3 pin, the one ``ledger_api_v1v2_1.71.0.0.golden.json``
was recorded with); the image ID is stored in the golden.

The V3 ``toData`` evidence (``plutus.tx_info_to_data`` on the Conway PV3
``tiResult``\\ s) is in the V1/V2 golden and is not recorded again.

Each entry keeps the SHA-256 of its request (``json.dumps(case,
sort_keys=True)``) and the oracle's verdict. For a ``Just`` the re-encoding
``serialiseData (toBuiltinData parsed)`` is kept as its SHA-256
(``data_sha256``) and length, not its bytes: the requests are rebuilt from
the cases, and the golden contexts are tens of kilobytes each.

Usage::

    python tests/oracle/record_ledger_api_v3.py write <dir>      # <dir>/requests.jsonl
    docker run --rm -i <ledger-oracle image> serve < <dir>/requests.jsonl > <dir>/answers.jsonl
    python tests/oracle/record_ledger_api_v3.py record <dir> [<image id>]
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ledger_api_v3_cases import from_data_cases  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "ledger_api_v3_1.71.0.0.golden.json"


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "requests.jsonl", "w") as f:
        for name, case in from_data_cases().items():
            f.write(
                json.dumps(
                    {
                        "id": f"from_data/{name}",
                        "op": "plutus.ledger_api_from_data",
                        **case,
                    }
                )
                + "\n"
            )


def request_sha256(case: dict) -> str:
    """The SHA-256 of a case's request, as the golden stores it."""
    return hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()


def _compact(answer: dict) -> dict:
    out = {k: v for k, v in answer.items() if k != "data"}
    if "data" in answer:
        raw = bytes.fromhex(answer["data"])
        out["data_sha256"] = hashlib.sha256(raw).hexdigest()
        out["data_len"] = len(raw)
    return out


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
    golden["from_data"] = {
        name: {
            "request_sha256": request_sha256(case),
            "answer": _compact(answers[f"from_data/{name}"]),
        }
        for name, case in from_data_cases().items()
    }
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    if cmd == "write":
        write(d)
    else:
        record(d, *sys.argv[3:4])
