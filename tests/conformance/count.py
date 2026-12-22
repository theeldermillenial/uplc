"""Count plutus conformance corpus results per tier, ignoring the known-failure list.

Usage::

    uv run python tests/conformance/count.py            # print the counts
    uv run python tests/conformance/count.py --write    # also rewrite the known-failure list

Runs ``tests/test_plutus_conformance.py`` with ``UPLC_CONFORMANCE_IGNORE_KNOWN=1``
so every case is a plain pass/fail, then tallies the JUnit report.
"""

from __future__ import annotations

import collections
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
KNOWN = HERE / "known_failures_1.71.0.0.txt"

HEADER = """\
# Plutus 1.71.0.0 conformance cases uplc does not pass yet (tier::case).
# tests/test_plutus_conformance.py marks these xfail(strict=True).
# Regenerate with: uv run python tests/conformance/count.py --write
"""


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        env = dict(os.environ, UPLC_CONFORMANCE_IGNORE_KNOWN="1")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                str(ROOT / "tests" / "test_plutus_conformance.py"),
                f"--junitxml={report}",
            ],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
        )
        tree = ET.parse(report)
    counts: dict[str, collections.Counter] = collections.defaultdict(
        collections.Counter
    )
    failing: list[str] = []
    for tc in tree.iter("testcase"):
        name = tc.get("name", "")
        if "[" not in name:
            continue
        cid = name[name.index("[") + 1 : -1]
        tier = cid.split("::", 1)[0]
        bad = tc.find("failure") is not None or tc.find("error") is not None
        counts[tier]["fail" if bad else "pass"] += 1
        if bad:
            failing.append(cid)
    total = collections.Counter()
    for tier in ("eval", "budget", "flat", "flat_expected"):
        c = counts[tier]
        total.update(c)
        print(f"{tier:14} pass {c['pass']:5}  fail {c['fail']:5}")
    print(f"{'total':14} pass {total['pass']:5}  fail {total['fail']:5}")
    if "--write" in sys.argv:
        KNOWN.write_text(HEADER + "".join(f"{f}\n" for f in sorted(failing)))
        print(f"wrote {len(failing)} entries to {KNOWN.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
