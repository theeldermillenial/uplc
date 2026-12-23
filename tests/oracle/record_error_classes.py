"""Record ``tests/golden/corpus_error_classes.golden.json`` from the Haskell ``uplc``.

For every plutus 1.71.0.0 conformance case whose ``.uplc.expected`` is
``evaluation failure``, the Haskell ``uplc evaluate`` names the error
(``MachineError`` or ``CekUserError``) and the budget spent until it. The
corpus itself only records "evaluation failure"; this golden pins *which*
failure, so uplc's typed errors (:mod:`uplc.evaluation_exception`) are
checked against Haskell's.

Usage::

    python tests/oracle/record_error_classes.py write <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run.sh /w
    python tests/oracle/record_error_classes.py record <dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from record_deep_terms import failure_record  # noqa: E402

TESTS = Path(__file__).parent.parent
CORPUS = TESTS / "conformance" / "plutus-1.71.0.0" / "evaluation"
GOLDEN = TESTS / "golden" / "corpus_error_classes.golden.json"

RUN = """#!/bin/sh
cd "${1:-/w}" || exit 1
for f in *.uplc; do
  c=${f%.uplc}
  uplc evaluate -c -i "$f" >"$c.out" 2>"$c.err"
  echo $? >"$c.rc"
done
"""


def failing_cases() -> list:
    out = []
    for exp in sorted(CORPUS.rglob("*.uplc.expected")):
        if exp.read_text().strip() == "evaluation failure":
            case = exp.parent
            out.append(case.relative_to(CORPUS).as_posix())
    return out


def _file_name(case: str) -> str:
    return case.replace("/", "__")


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for case in failing_cases():
        name = case.rsplit("/", 1)[-1]
        src = CORPUS / case / f"{name}.uplc"
        (root / f"{_file_name(case)}.uplc").write_text(src.read_text())
    (root / "run.sh").write_text(RUN)


def record(root: Path) -> None:
    golden: dict = {"uplc": "plutus 1.71.0.0 uplc evaluate -c", "cases": {}}
    for case in failing_cases():
        base = str(root / _file_name(case))
        rc = int(Path(base + ".rc").read_text().strip())
        assert rc != 0, f"Haskell evaluated {case}"
        text = Path(base + ".out").read_text() + Path(base + ".err").read_text()
        golden["cases"][case] = failure_record(text)
    GOLDEN.write_text(json.dumps(golden, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](d)
