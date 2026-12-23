"""Record ``tests/golden/unlifting_order.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_unlifting_order.py write <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run.sh /w
    python tests/oracle/record_unlifting_order.py record <dir>

The image is the oracle sidecar's (vibe-node infra/plutus-oracle), which ships
the plutus 1.71.0.0 ``uplc``. Each case of :mod:`unlifting_order_cases` is
evaluated in counting mode (error class and budget spent) and, for the cases
in ``RESTRICTING``, in restricting mode (error class and remaining budget).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import unlifting_order_cases as cases_module  # noqa: E402
from record_deep_terms import _REMAINING, failure_record  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "unlifting_order.golden.json"

RUN = """#!/bin/sh
cd "${1:-/w}" || exit 1
for f in *.uplc; do
  c=${f%.uplc}
  uplc evaluate -c -i "$f" >"$c.out" 2>"$c.err"
  echo $? >"$c.rc"
done
while read -r c cpu mem; do
  uplc evaluate -R "$cpu:$mem" -i "$c.uplc" </dev/null >"$c.R.out" 2>"$c.R.err"
  echo $? >"$c.R.rc"
done <restricting.txt
"""


def program(body: str) -> str:
    return f"(program 1.1.0 {body})\n"


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for case, body in cases_module.CASES.items():
        (root / f"{case}.uplc").write_text(program(body))
    (root / "restricting.txt").write_text(
        "".join(
            f"{c} {cpu} {mem}\n" for c, (cpu, mem) in cases_module.RESTRICTING.items()
        )
    )
    (root / "run.sh").write_text(RUN)


def record(root: Path) -> None:
    golden: dict = {"uplc": "plutus 1.71.0.0 uplc evaluate", "cases": {}}
    for case, body in cases_module.CASES.items():
        rc = int((root / f"{case}.rc").read_text().strip())
        assert rc != 0, f"Haskell evaluated {case}"
        text = (root / f"{case}.out").read_text() + (root / f"{case}.err").read_text()
        entry: dict = {
            "program": program(body).strip(),
            "counting": failure_record(text),
        }
        if case in cases_module.RESTRICTING:
            cpu, mem = cases_module.RESTRICTING[case]
            rtext = (root / f"{case}.R.out").read_text() + (
                root / f"{case}.R.err"
            ).read_text()
            rrec = failure_record(rtext)
            rrec.pop("cpu", None)
            rrec.pop("mem", None)
            rrec.update(cpu_limit=cpu, mem_limit=mem)
            if rrec["error"] == "CekOutOfExError":
                m = _REMAINING.search(rtext)
                rrec["remaining"] = [int(m.group(1)), int(m.group(2))]
            entry["restricting"] = rrec
        golden["cases"][case] = entry
    GOLDEN.write_text(json.dumps(golden, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](d)
