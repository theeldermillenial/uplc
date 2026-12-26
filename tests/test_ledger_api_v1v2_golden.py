"""The recorded V1/V2 ledger-API golden still matches the cases it was recorded from.

``tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`` stores, per case, the
ledger oracle's answer and the SHA-256 of the request
(``tests/oracle/record_ledger_api_v1v2.py``). If a case changes, its hash no
longer matches and the golden must be recorded again.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / "oracle"))
from ledger_api_v1v2_cases import from_data_cases, tx_info_cases  # noqa: E402
from record_ledger_api_v1v2 import request_sha256  # noqa: E402

GOLDEN_PATH = HERE / "golden" / "ledger_api_v1v2_1.71.0.0.golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text()) if GOLDEN_PATH.exists() else None
needs_golden = pytest.mark.skipif(
    GOLDEN is None,
    reason="ledger_api_v1v2_1.71.0.0.golden.json is not recorded yet "
    "(see tests/oracle/record_ledger_api_v1v2.py)",
)


@needs_golden
@pytest.mark.parametrize(
    ("group", "cases"), [("tx_info", tx_info_cases), ("from_data", from_data_cases)]
)
def test_the_golden_answers_the_current_cases(group, cases):
    current = cases()
    recorded = GOLDEN[group]
    assert sorted(recorded) == sorted(current)
    stale = [
        n
        for n, c in current.items()
        if recorded[n]["request_sha256"] != request_sha256(c)
    ]
    assert stale == []
    assert all(e["answer"]["ok"] is True for e in recorded.values())


@needs_golden
def test_the_golden_names_its_oracle_image():
    assert GOLDEN["oracle_image"].startswith("sha256:")
