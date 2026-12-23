"""Record ``tests/golden/crypto_boundaries.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_crypto_boundaries.py write <dir>
    # evaluate every <dir>/<case>.uplc with the plutus 1.71.0.0 release uplc
    # (a static build linking libsecp256k1 0.3.2, as cardano-node 11.2.4 does):
    #   uplc evaluate -c -i <case>.uplc > <case>.out 2> <case>.err; echo $? > <case>.rc
    python tests/oracle/record_crypto_boundaries.py record <dir>

``write`` lays out the programs of :mod:`crypto_boundary_cases`; ``record``
reads the outputs back: the failure, or the result and the budget. The
default semantics variant and cost model of ``uplc evaluate`` are those of
the newest variant, as in the conformance corpus.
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
        stdout = (root / f"{case}.out").read_text()
        rc = int((root / f"{case}.rc").read_text().strip())
        if rc != 0:
            golden[case] = {"program_sha256": sha, "kind": "fail"}
            continue
        m = _BUDGET.search(stdout)
        golden[case] = {
            "program_sha256": sha,
            "kind": "ok",
            "result": normalize(_BUDGET.sub("", stdout)),
            "cpu": int(m.group(1)),
            "mem": int(m.group(2)),
        }
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, root = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](root)
