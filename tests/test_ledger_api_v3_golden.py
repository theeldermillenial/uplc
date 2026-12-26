"""The recorded V3 ledger-API golden still matches the cases it was recorded from.

``tests/golden/ledger_api_v3_1.71.0.0.golden.json`` stores, per case, the
ledger oracle's answer and the SHA-256 of the request
(``tests/oracle/record_ledger_api_v3.py``). If a case changes, its hash no
longer matches and the golden must be recorded again.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / "oracle"))
from ledger_api_v3_cases import from_data_cases  # noqa: E402
from record_ledger_api_v3 import request_sha256  # noqa: E402

GOLDEN = json.loads(
    (HERE / "golden" / "ledger_api_v3_1.71.0.0.golden.json").read_text()
)


def test_the_golden_answers_the_current_cases():
    current = from_data_cases()
    recorded = GOLDEN["from_data"]
    assert sorted(recorded) == sorted(current)
    stale = [
        n
        for n, c in current.items()
        if recorded[n]["request_sha256"] != request_sha256(c)
    ]
    assert stale == []
    assert all(e["answer"]["ok"] is True for e in recorded.values())


def test_the_golden_names_its_oracle_image():
    # vibe-node's wave-E3 ledger-oracle pin, the image the V1/V2 golden used.
    assert GOLDEN["oracle_image"] == (
        "sha256:04ad95cf9927c106081debb205aef13eafb5d07d161f9b4778f1af704d723f85"
    )
