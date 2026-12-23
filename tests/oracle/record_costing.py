"""Record ``tests/golden/costing_1.71.0.0.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_costing.py write <dir>
    # lays out <dir>/<case>.uplc and <dir>/run.sh; run.sh evaluates every case
    # with the plutus 1.71.0.0 ``uplc`` under each of its variants:
    #   uplc evaluate -S <variant> (-c | -R cpu:mem) -i <case>.uplc
    # writing stdout+stderr to out/<case>.<variant>.out and the exit code to
    # out/<case>.<variant>.rc. Run it where that ``uplc`` is on the PATH, e.g.
    #   docker run --rm -v <dir>:/w -w /w --entrypoint sh <plutus-1.71 uplc image> run.sh
    python tests/oracle/record_costing.py record <dir>

``record`` keeps, per case and variant, the exit code, the two budget numbers
Haskell prints (spent in counting mode, remaining in restricting mode, also on
failure) and, for a success, the result with whitespace normalised.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import costing_cases  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "costing_1.71.0.0.golden.json"
_CPU = re.compile(r"^CPU budget:\s+(-?\d+)\s*$", re.M)
_MEM = re.compile(r"^Memory budget:\s+(-?\d+)\s*$", re.M)


def normalize(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", text))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    lines = ["set -u", "mkdir -p out"]
    for name, case in costing_cases.cases().items():
        (root / f"{name}.uplc").write_text(case["program"] + "\n")
        mode = (
            "-c"
            if case["mode"] == costing_cases.COUNTING
            else "-R %d:%d" % tuple(case["budget"])
        )
        for v in case["variants"]:
            out = f"out/{name}.{v}"
            lines.append(
                f"uplc evaluate -S {v} {mode} -i {name}.uplc > {out}.out 2>&1; echo $? > {out}.rc"
            )
    (root / "run.sh").write_text("\n".join(lines) + "\n")


def record(root: Path) -> None:
    golden: dict = {}
    for name, case in costing_cases.cases().items():
        entry = {
            "program_sha256": sha256(case["program"] + "\n"),
            "mode": case["mode"],
            "variants": {},
        }
        if "budget" in case:
            entry["budget"] = case["budget"]
        for v in case["variants"]:
            base = root / "out"
            text = (base / f"{name}.{v}.out").read_text()
            rc = int((base / f"{name}.{v}.rc").read_text().strip())
            cpu = _CPU.search(text)
            mem = _MEM.search(text)
            rec = {"rc": rc, "cpu": int(cpu.group(1)), "mem": int(mem.group(1))}
            if rc == 0:
                rec["result"] = normalize(text[: cpu.start()])
            entry["variants"][v] = rec
        golden[name] = entry
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, root = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](root)
