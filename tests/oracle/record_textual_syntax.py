"""Record ``tests/golden/textual_syntax_1.71.0.0.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_textual_syntax.py write <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run.sh /w
    python tests/oracle/record_textual_syntax.py record <dir>

The image is the oracle sidecar's (vibe-node infra/plutus-oracle), which ships
the plutus 1.71.0.0 ``uplc``. ``uplc print`` parses a program with plutus-core's
parser and pretty-prints it (or fails with a parse error). Each case of
:mod:`textual_syntax_cases` is run through it, and so is uplc's own ``dumps``
of every accepted case, so the golden also shows that what uplc prints is
plutus-core syntax.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import textual_syntax_cases as cases_module  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "textual_syntax_1.71.0.0.golden.json"

RUN = """#!/bin/sh
cd "${1:-/w}" || exit 1
for f in *.uplc; do
  c=${f%.uplc}
  uplc print -i "$f" >"$c.out" 2>"$c.err"
  echo $? >"$c.rc"
done
"""


def write(root: Path) -> None:
    from uplc.tools import dumps, parse

    root.mkdir(parents=True, exist_ok=True)
    for case, text in {**cases_module.REJECTED, **cases_module.ACCEPTED}.items():
        (root / f"{case}.uplc").write_text(text + "\n")
    for case, text in cases_module.ACCEPTED.items():
        (root / f"{case}.dumps.uplc").write_text(dumps(parse(text)) + "\n")
    (root / "run.sh").write_text(RUN)


def _run(root: Path, name: str) -> dict:
    rc = int((root / f"{name}.rc").read_text().strip())
    if rc == 0:
        return {"accepted": True, "print": (root / f"{name}.out").read_text().strip()}
    err = (root / f"{name}.err").read_text()
    assert "uplc:" in err, f"{name}: rc {rc} without a parse error: {err!r}"
    return {"accepted": False}


def record(root: Path) -> None:
    golden: dict = {"uplc": "plutus 1.71.0.0 uplc print", "cases": {}}
    for case, text in cases_module.REJECTED.items():
        golden["cases"][case] = {"program": text, "haskell": _run(root, case)}
    for case, text in cases_module.ACCEPTED.items():
        golden["cases"][case] = {
            "program": text,
            "haskell": _run(root, case),
            "uplc_dumps": (root / f"{case}.dumps.uplc").read_text().strip(),
            "haskell_of_uplc_dumps": _run(root, f"{case}.dumps"),
        }
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    {"write": write, "record": record}[sys.argv[1]](Path(sys.argv[2]))
