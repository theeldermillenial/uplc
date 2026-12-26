"""Record ``tests/golden/random_terms.golden.json`` from the Haskell ``uplc``.

Usage::

    PYTHONHASHSEED=0 python tests/oracle/record_random_terms.py write <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run.sh /w
    python tests/oracle/record_random_terms.py record <dir> <image-id>

``write`` draws the corpus of :mod:`random_term_cases` and lays every program
out as ``<case>.flat`` (or ``<case>.uplc`` when it holds a BLS12-381 point,
which has no flat encoding), with ``jobs.txt``. ``run.sh`` (in the oracle
sidecar image, which ships the plutus 1.71.0.0 ``uplc``) evaluates each program
twice, both under the default builtin semantics variant G and its cost model E:

* counting mode, ``uplc evaluate -c``: the result (re-encoded as flat, so it
  compares up to alpha-equivalence) or the error class, and the exact budget
  spent, until the failure for a failing term;
* restricting mode, ``uplc evaluate -R <cpu>:<mem>``, at a limit drawn per case
  from a seeded ``random.Random``: below, at or above what the term costs
  (as this fork's CEK counts it), so the out-of-budget point and the remaining
  budget are checked as well as the spend points.

A term this fork's CEK cannot finish within a whole transaction's budget
(10,000,000,000 CPU, 14,000,000 memory; ``maxTxExecutionUnits`` of the
mainnet protocol parameters) is recorded in restricting mode at that limit
only: ``uplc evaluate -c`` would not terminate on it.

``record`` reads the outputs back into the golden file, pinning every program
by its stored bytes and the image by its ID.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import random_term_cases as cases_module  # noqa: E402
from record_deep_terms import failure_record  # noqa: E402

from uplc.cost_model import (  # noqa: E402
    Budget,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
)
from uplc.flat_encoder import FlatEncodeError, encode_program  # noqa: E402
from uplc.machine import Machine  # noqa: E402
from uplc.semantics import NEWEST_SEMANTICS_VARIANT  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "random_terms.golden.json"
#: ``maxTxExecutionUnits`` (mainnet protocol parameters since Alonzo, CPU raised to 10e9).
TX_CAP = (10_000_000_000, 14_000_000)
#: A term whose evaluation by this fork's CEK takes longer is left out (CI time).
SLOW_S = 2.0
_BUDGET = re.compile(r"CPU budget:\s*(-?\d+)\s*Memory budget:\s*(-?\d+)")
_REMAINING = re.compile(r"cpu:\s*(-?\d+)\s*\|\s*mem:\s*(-?\d+)")

RUN = r"""#!/bin/sh
# One job per line of jobs.txt: <name> <mode> <cpu> <mem> <version>.
cd "${1:-/w}" || exit 1
one() {
  n=$1; mode=$2; cpu=$3; mem=$4; ver=$5
  [ -f "$n.R.rc" ] && return 0
  if [ -f "$n.flat" ]; then f="$n.flat"; else f="$n.uplc"; fi
  if [ "$mode" = counting ]; then
    timeout 300 uplc evaluate -c -i "$f" >"$n.out" 2>"$n.err"
    echo $? >"$n.rc"
    if [ "$(cat "$n.rc")" = 0 ]; then
      { printf '(program %s ' "$ver"; sed '/^CPU budget:/,$d' "$n.out"; printf ')\n'; } >"$n.result.uplc"
      uplc convert -i "$n.result.uplc" --if textual --of flat -o "$n.result.flat" 2>"$n.result.err"
    fi
  fi
  timeout 300 uplc evaluate -R "$cpu:$mem" -i "$f" >"$n.R.out" 2>"$n.R.err"
  echo $? >"$n.R.rc"
}
if [ "${2:-}" = one ]; then shift 2; one "$@"; exit 0; fi
xargs -P "$(nproc)" -L 1 sh "$0" "$PWD" one <jobs.txt
"""


def machine(budget: Budget | None = None) -> Machine:
    """``uplc evaluate``: cost model E, variant G (as ``tests/test_cek_errors.py``)."""
    return Machine(
        budget or Budget(cpu=1 << 256, memory=1 << 256),
        default_cek_machine_cost_model_for_testing(),
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def file_name(case: str) -> str:
    return case.replace("/", "__")


def restricting_limit(case: str, cpu: int, mem: int) -> tuple:
    """A seeded limit around the term's cost: short in CPU, memory or both, exact, or ample."""
    seed = int.from_bytes(hashlib.sha256(case.encode()).digest()[:8], "big")
    rnd = random.Random(cases_module.SEED ^ seed)
    shape = rnd.choice(["cpu", "mem", "both", "exact", "ample", "startup"])
    if shape == "cpu":
        return rnd.randrange(0, max(cpu, 1)), mem + 1000
    if shape == "mem":
        return cpu + 10**6, rnd.randrange(0, max(mem, 1))
    if shape == "both":
        return rnd.randrange(0, max(cpu, 1)), rnd.randrange(0, max(mem, 1))
    if shape == "exact":
        return cpu, mem
    if shape == "startup":
        return rnd.randrange(0, 200), rnd.randrange(0, 200)
    return cpu * 2 + 10**6, mem * 2 + 1000


def encode(program) -> tuple:
    """``("flat", bytes)``, or ``("text", str)`` for a program holding a BLS12-381 point."""
    try:
        return "flat", encode_program(program)
    except FlatEncodeError:
        return "text", program.dumps()


def write(root: Path) -> None:
    # ``uplc_expr_all_bound`` binds the free names of a set in a drawn order, so
    # the draws depend on string hashing: fix it to make the corpus reproducible.
    if os.environ.get("PYTHONHASHSEED") != "0":
        raise SystemExit("run write with PYTHONHASHSEED=0")
    root.mkdir(parents=True, exist_ok=True)
    manifest: dict = {}
    jobs = []
    slow = 0
    for case, program in cases_module.generate().items():
        kind, payload = encode(program)
        start = time.perf_counter()
        r = machine(Budget(*TX_CAP)).eval(program)
        elapsed = time.perf_counter() - start
        if elapsed > SLOW_S:
            slow += 1
            continue
        version = ".".join(map(str, program.version))
        if type(r.result).__name__ == "CekOutOfExError":
            mode, limit = "capped", TX_CAP
        else:
            mode, limit = "counting", restricting_limit(case, r.cost.cpu, r.cost.memory)
        name = file_name(case)
        if kind == "flat":
            (root / f"{name}.flat").write_bytes(payload)
        else:
            (root / f"{name}.uplc").write_text(payload + "\n")
        manifest[case] = {
            kind: payload.hex() if kind == "flat" else payload,
            "mode": mode,
            "limit": list(limit),
        }
        jobs.append(f"{name} {mode} {limit[0]} {limit[1]} {version}\n")
    (root / "jobs.txt").write_text("".join(jobs))
    (root / "run.sh").write_text(RUN)
    (root / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
    print(f"{len(manifest)} cases written, {slow} left out as slow")


def _read(path: Path) -> str:
    return path.read_text() if path.exists() else ""


def normalize_text(text: str) -> str:
    """Whitespace-insensitive (Haskell's pretty printer breaks long terms over lines)."""
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([)\]])", r"\1", re.sub(r"([(\[])\s+", r"\1", text))


def record(root: Path, image: str) -> None:
    manifest = json.loads((root / "manifest.json").read_text())
    golden: dict = {
        "uplc": "plutus 1.71.0.0 uplc evaluate -c and -R <cpu>:<mem>, builtin semantics variant G (default), cost model E",
        "image": image,
        "seed": cases_module.SEED,
        "cases": {},
    }
    for case, entry in manifest.items():
        base = root / file_name(case)
        rec: dict = {k: entry[k] for k in ("flat", "text") if k in entry}
        if entry["mode"] == "counting":
            rc = int(_read(Path(f"{base}.rc")).strip())
            out = _read(Path(f"{base}.out"))
            if rc == 124:
                rec["counting"] = {"kind": "timeout"}
            elif rc != 0:
                rec["counting"] = failure_record(out + _read(Path(f"{base}.err")))
            else:
                m = _BUDGET.search(out)
                res: dict = {
                    "kind": "ok",
                    "cpu": int(m.group(1)),
                    "mem": int(m.group(2)),
                }
                flat = Path(f"{base}.result.flat")
                # ``uplc convert`` fails (after writing part of the file) on a
                # BLS12-381 point: Flat encoding is not supported (G1.hs:81).
                if flat.exists() and not _read(Path(f"{base}.result.err")).strip():
                    res["result_flat_sha256"] = hashlib.sha256(
                        flat.read_bytes()
                    ).hexdigest()
                else:
                    res["result_text"] = normalize_text(_BUDGET.sub("", out))
                rec["counting"] = res
        rrc = int(_read(Path(f"{base}.R.rc")).strip())
        rout = _read(Path(f"{base}.R.out")) + _read(Path(f"{base}.R.err"))
        cpu, mem = entry["limit"]
        r: dict = {"cpu_limit": cpu, "mem_limit": mem}
        if rrc == 124:
            r["kind"] = "timeout"
        elif rrc != 0:
            r.update(failure_record(rout))
            r.pop("cpu", None)
            r.pop("mem", None)
            m = _REMAINING.search(rout)
            if r["error"] == "CekOutOfExError" and m:
                r["remaining"] = [int(m.group(1)), int(m.group(2))]
        else:
            m = _BUDGET.search(rout)
            r["kind"] = "ok"
            r["remaining"] = [int(m.group(1)), int(m.group(2))]
        rec["restricting"] = r
        golden["cases"][case] = rec
    GOLDEN.write_text(json.dumps(golden, indent=0, sort_keys=True) + "\n")
    print(f"{len(golden['cases'])} cases recorded")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    if cmd == "write":
        write(d)
    else:
        record(d, sys.argv[3])
