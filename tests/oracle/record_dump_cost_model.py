"""Record ``tests/golden/dump_cost_model_1.71.0.0.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_dump_cost_model.py write <dir>
    # writes <dir>/run.sh, which runs, for every semantics variant A to G,
    #   uplc dump-cost-model -S <variant> > out/<variant>.json
    # Run it where the plutus 1.71.0.0 ``uplc`` is on the PATH, e.g.
    #   docker run --rm -v <dir>:/w -w /w --entrypoint sh <plutus-1.71 uplc image> run.sh
    python tests/oracle/record_dump_cost_model.py record <dir>

``uplc dump-cost-model`` and ``plc dump-model`` both run ``runDumpModel``
(plutus-ledger-api/executables/src/PlutusCore/Executable/Common.hs:531-534):
the JSON encoding of ``defaultCostModelParamsForVariant``, i.e. the flattened
machine and builtin parameters of the variant's cost model.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

GOLDEN = (
    Path(__file__).parent.parent / "golden" / "dump_cost_model_1.71.0.0.golden.json"
)
VARIANTS = "ABCDEFG"


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    lines = ["set -eu", "mkdir -p out", "uplc --version > out/version.txt"]
    for v in VARIANTS:
        lines.append(f"uplc dump-cost-model -S {v} > out/{v}.json")
    (root / "run.sh").write_text("\n".join(lines) + "\n")


def record(root: Path) -> None:
    version = (root / "out" / "version.txt").read_text().split()[0]
    golden = {
        "uplc_version": version,
        "variants": {
            v: json.loads((root / "out" / f"{v}.json").read_text()) for v in VARIANTS
        },
    }
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, root = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](root)
