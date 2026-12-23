"""Record ``tests/golden/crypto_boundaries.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_crypto_boundaries.py write <dir>
    # evaluate every <dir>/<case>.uplc with the plutus 1.71.0.0 release uplc
    # (a static build linking libsecp256k1 0.3.2, as cardano-node 11.2.4 does),
    # for each semantics variant V in E and G (G is the conformance corpus's):
    #   uplc evaluate -c -S V -i <case>.uplc > V/<case>.out 2> V/<case>.err
    #   echo $? > V/<case>.rc
    python tests/oracle/record_crypto_boundaries.py record <dir>

``write`` lays out the programs of :mod:`crypto_boundary_cases`; ``record``
reads the outputs back: per variant, the failure, or the result and the budget.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import crypto_boundary_cases as cases_module  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "crypto_boundaries.golden.json"
VARIANTS = "EG"
_BUDGET = re.compile(r"CPU budget:\s*(\d+)\s*Memory budget:\s*(\d+)")


def normalize(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", text))


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for case, program in cases_module.crypto_boundary_cases().items():
        (root / f"{case}.uplc").write_text(program + "\n")


def record(root: Path) -> None:
    golden: dict = {}
    for case, program in cases_module.crypto_boundary_cases().items():
        sha = hashlib.sha256((program + "\n").encode()).hexdigest()
        entry: dict = {"program_sha256": sha, "variants": {}}
        for v in VARIANTS:
            stdout = (root / v / f"{case}.out").read_text()
            rc = int((root / v / f"{case}.rc").read_text().strip())
            if rc != 0:
                entry["variants"][v] = {"kind": "fail"}
                continue
            m = _BUDGET.search(stdout)
            entry["variants"][v] = {
                "kind": "ok",
                "result": normalize(_BUDGET.sub("", stdout)),
                "cpu": int(m.group(1)),
                "mem": int(m.group(2)),
            }
        golden[case] = entry
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, root = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](root)
