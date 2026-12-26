"""Record ``tests/golden/max_budget.golden.json`` from the Haskell ``uplc``.

Usage, with the plutus 1.71.0.0 ``uplc`` of the oracle sidecar image and
``tests/oracle/run_deep_terms.sh`` (which evaluates every ``<dir>/*.flat`` in
counting mode and every ``restricting.txt`` line in restricting mode)::

    python tests/oracle/record_max_budget.py probe <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run_deep_terms.sh /w
    python tests/oracle/record_max_budget.py fit <dir>
    docker run --rm -v <dir>:/w --entrypoint sh <plutus-oracle-image> /w/run_deep_terms.sh /w
    python tests/oracle/record_max_budget.py record <dir>

(copy ``run_deep_terms.sh`` into ``<dir>`` first). ``probe`` writes each
workload at 100 and 200 iterations. Every iteration of a workload costs the
same, so the Haskell budget is affine in ``n``; ``fit`` takes the largest
``n`` whose budget fits :data:`max_budget_cases.TX_BUDGET` and writes the
programs at ``n`` and ``n + 1``, each also to be run in restricting mode at
that budget. ``record`` checks that Haskell's counts at ``n`` and ``n + 1``
are the affine prediction, that ``n`` fits and ``n + 1`` does not (Haskell
runs out of budget), and writes the golden.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import max_budget_cases as cases  # noqa: E402
from record_deep_terms import _BUDGET, _REMAINING, failure_record  # noqa: E402

from uplc.flat_encoder import encode_program  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "max_budget.golden.json"
PROBES = (100, 200)


def _write(root: Path, name: str, workload: str, n: int) -> None:
    (root / f"{name}.flat").write_bytes(encode_program(cases.program(workload, n)))


def _counting(root: Path, name: str) -> dict:
    rc = int((root / f"{name}.rc").read_text().strip())
    out = (root / f"{name}.out").read_text()
    if rc != 0:
        return failure_record(out + (root / f"{name}.err").read_text())
    m = _BUDGET.search(out)
    return {
        "kind": "ok",
        "cpu": int(m.group(1)),
        "mem": int(m.group(2)),
        "result_flat_sha256": hashlib.sha256(
            (root / f"{name}.result.flat").read_bytes()
        ).hexdigest(),
    }


def _restricting(root: Path, name: str) -> dict:
    rc = int((root / f"{name}.R.rc").read_text().strip())
    text = (root / f"{name}.R.out").read_text() + (root / f"{name}.R.err").read_text()
    cpu, mem = cases.TX_BUDGET
    rec: dict = {"cpu_limit": cpu, "mem_limit": mem}
    if rc == 0:
        # On success, restricting mode prints the budget left over.
        m = _BUDGET.search(text)
        rec.update(kind="ok", remaining=[int(m.group(1)), int(m.group(2))])
        return rec
    rec.update(failure_record(text))
    # In restricting mode uplc prints the remaining budget, not the spent one.
    rec.pop("cpu", None)
    rec.pop("mem", None)
    m = _REMAINING.search(text)
    if rec["error"] == "CekOutOfExError" and m:
        rec["remaining"] = [int(m.group(1)), int(m.group(2))]
    return rec


def _affine(root: Path, workload: str) -> tuple:
    """(cpu, mem) at 0 iterations and per iteration, from the two probes."""
    (c1, m1), (c2, m2) = (
        (r["cpu"], r["mem"])
        for r in (_counting(root, f"{workload}.probe{p}") for p in PROBES)
    )
    span = PROBES[1] - PROBES[0]
    assert (c2 - c1) % span == 0 and (m2 - m1) % span == 0, workload
    dc, dm = (c2 - c1) // span, (m2 - m1) // span
    return c1 - PROBES[0] * dc, m1 - PROBES[0] * dm, dc, dm


def probe(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for w in cases.WORKLOADS:
        for p in PROBES:
            _write(root, f"{w}.probe{p}", w, p)


def fit(root: Path) -> None:
    cpu, mem = cases.TX_BUDGET
    lines = []
    for w in cases.WORKLOADS:
        c0, m0, dc, dm = _affine(root, w)
        n = min((cpu - c0) // dc, (mem - m0) // dm)
        _write(root, f"{w}.fit", w, n)
        _write(root, f"{w}.over", w, n + 1)
        lines += [f"{w}.fit {cpu} {mem}\n", f"{w}.over {cpu} {mem}\n"]
        (root / f"{w}.n").write_text(f"{n}\n")
    (root / "restricting.txt").write_text("".join(lines))


def record(root: Path) -> None:
    cpu, mem = cases.TX_BUDGET
    golden: dict = {
        "uplc": "plutus 1.71.0.0 uplc evaluate (variant G, cost model E)",
        "tx_budget": [cpu, mem],
        "workloads": {},
    }
    for w in cases.WORKLOADS:
        n = int((root / f"{w}.n").read_text())
        c0, m0, dc, dm = _affine(root, w)
        entry: dict = {"n": n}
        for tag, k in (("fit", n), ("over", n + 1)):
            flat = encode_program(cases.program(w, k))
            assert (root / f"{w}.{tag}.flat").read_bytes() == flat, (w, tag)
            counting = _counting(root, f"{w}.{tag}")
            assert counting["kind"] == "ok", (w, tag, counting)
            assert (counting["cpu"], counting["mem"]) == (c0 + k * dc, m0 + k * dm)
            entry[tag] = {
                "program_sha256": hashlib.sha256(flat).hexdigest(),
                "counting": counting,
                "restricting": _restricting(root, f"{w}.{tag}"),
            }
        fits = entry["fit"]["counting"]
        assert fits["cpu"] <= cpu and fits["mem"] <= mem, w
        assert entry["fit"]["restricting"]["kind"] == "ok", w
        assert entry["over"]["restricting"].get("error") == "CekOutOfExError", w
        golden["workloads"][w] = entry
    GOLDEN.write_text(json.dumps(golden, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"probe": probe, "fit": fit, "record": record}[cmd](d)
