"""Record ``tests/golden/cek_error_show_1.71.0.0.golden.json`` from the Haskell ``uplc``.

For every program of ``cek_error_show_cases.py`` the plutus 1.71.0.0
``uplc evaluate`` prints the ``CekEvaluationException`` to stderr with
``hPrint`` (``show`` = ``render . prettyPlcReadable``); the golden keeps that
text verbatim.

Usage::

    python tests/oracle/record_cek_error_show.py write <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run.sh /w
    python tests/oracle/record_cek_error_show.py record <dir>
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cek_error_show_cases import CASES  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "cek_error_show_1.71.0.0.golden.json"

RUN = """#!/bin/sh
cd "${1:-/w}" || exit 1
for f in *.uplc; do
  c=${f%.uplc}
  if [ -f "$c.budget" ]; then
    uplc evaluate -s -R "$(cat "$c.budget")" -i "$f" >"$c.out" 2>"$c.err"
  else
    uplc evaluate -s -i "$f" >"$c.out" 2>"$c.err"
  fi
  echo $? >"$c.rc"
done
"""


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, case in CASES.items():
        (root / f"{name}.uplc").write_text(case["program"])
        if case["budget"]:
            cpu, mem = case["budget"]
            (root / f"{name}.budget").write_text(f"{cpu}:{mem}")
    (root / "run.sh").write_text(RUN)


def record(root: Path) -> None:
    golden: dict = {
        "uplc": "plutus 1.71.0.0 uplc evaluate -s [-R cpu:mem] (stderr = show err)",
        "cases": {},
    }
    for name, case in CASES.items():
        rc = int((root / f"{name}.rc").read_text().strip())
        err = (root / f"{name}.err").read_text()
        assert rc != 0, f"Haskell evaluated {name}"
        golden["cases"][name] = {
            "program_sha256": hashlib.sha256(case["program"].encode()).hexdigest(),
            "stderr": err,
        }
    GOLDEN.write_text(json.dumps(golden, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](d)
