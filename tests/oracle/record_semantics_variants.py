"""Record ``tests/golden/semantics_variants.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_semantics_variants.py write <dir>
    # evaluate every <dir>/<set>/<case>.uplc with the plutus 1.71.0.0 ``uplc``:
    #   uplc evaluate -c -S <variant> -i <case>.uplc > out-<variant>/<case>.out 2> ....err
    #   and the exit code in out-<variant>/<case>.rc
    python tests/oracle/record_semantics_variants.py record <dir>
    # the same for the conformance corpus under variants A-F:
    python tests/oracle/record_semantics_variants.py write-corpus <dir>
    python tests/oracle/record_semantics_variants.py record-corpus <dir>

``write`` lays out the programs of :mod:`semantics_variant_cases`; ``record``
reads the outputs back. A result is kept as text, or as the SHA-256 of its text
with all whitespace removed when it is longer than 2000 characters (Haskell's
pretty printer lays long lists out without spaces). For a failed
evaluation only the failure is kept: the conformance suite does not compare
the budget of a failure either.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import semantics_variant_cases as cases_module  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "semantics_variants.golden.json"
SETS = {
    "variants": (cases_module.variant_cases, "ABCDEFG"),
    "batch7": (cases_module.batch7_and_misc_cases, "AG"),
}
LONG = 2000
_BUDGET = re.compile(r"CPU budget:\s*(\d+)\s*Memory budget:\s*(\d+)")


def normalize(text: str) -> str:
    # Whitespace-insensitive: Haskell's pretty printer breaks long terms over lines.
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", text))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def write(root: Path) -> None:
    for name, (gen, _) in SETS.items():
        d = root / name
        d.mkdir(parents=True, exist_ok=True)
        for case, program in gen().items():
            (d / f"{case}.uplc").write_text(program + "\n")


def record(root: Path) -> None:
    golden: dict = {}
    for name, (gen, variants) in SETS.items():
        out: dict = {}
        for case, program in gen().items():
            entry = {"program_sha256": sha256(program + "\n"), "variants": {}}
            for v in variants:
                base = root / name / f"out-{v}" / case
                stdout = base.with_suffix(".out").read_text()
                rc = int(base.with_suffix(".rc").read_text().strip())
                if rc != 0:
                    entry["variants"][v] = {"kind": "fail"}
                    continue
                m = _BUDGET.search(stdout)
                result = normalize(_BUDGET.sub("", stdout))
                rec = {"kind": "ok", "cpu": int(m.group(1)), "mem": int(m.group(2))}
                if len(result) > LONG:
                    rec["result_sha256"] = sha256(re.sub(r"\s+", "", result))
                else:
                    rec["result"] = result
                entry["variants"][v] = rec
            out[case] = entry
        golden[name] = out
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


CORPUS = Path(__file__).parent.parent / "conformance" / "plutus-1.71.0.0" / "evaluation"
CORPUS_GOLDEN = Path(__file__).parent.parent / "golden" / "corpus_variants.golden.json"
CORPUS_VARIANTS = "ABCDEF"


def corpus_cases() -> dict:
    """The corpus programs with a result in variant G, by ``tier``-style case id."""
    out = {}
    for p in sorted(CORPUS.rglob("*.uplc")):
        if p.stem != p.parent.name:
            continue
        expected = (p.parent / f"{p.name}.expected").read_text().strip()
        if expected == "parse/decode error":
            continue
        out[p.parent.relative_to(CORPUS).as_posix()] = p
    return out


def write_corpus(root: Path) -> None:
    d = root / "corpus"
    d.mkdir(parents=True, exist_ok=True)
    for cid, p in corpus_cases().items():
        (d / (cid.replace("/", "~") + ".uplc")).write_text(p.read_text())


def record_corpus(root: Path) -> None:
    """Per case and variant A-F: the failure, or the budget and the result.

    The result is ``"=G"`` when it is the one in ``.uplc.expected`` (variant G).
    """
    golden: dict = {}
    for cid, p in corpus_cases().items():
        g = re.sub(r"\s+", "", (p.parent / f"{p.name}.expected").read_text())
        entry = {}
        for v in CORPUS_VARIANTS:
            base = root / "corpus" / f"out-{v}" / cid.replace("/", "~")
            stdout = base.with_suffix(".out").read_text()
            rc = int(base.with_suffix(".rc").read_text().strip())
            if rc != 0:
                entry[v] = ["fail"]
                continue
            m = _BUDGET.search(stdout)
            result = normalize(_BUDGET.sub("", stdout))
            m_version = re.match(r"\(program([0-9.]+)", g)
            compact = re.sub(r"\s+", "", result)
            same = (
                m_version is not None and g == f"(program{m_version.group(1)}{compact})"
            )
            entry[v] = [int(m.group(1)), int(m.group(2)), "=G" if same else result]
        golden[cid] = entry
    CORPUS_GOLDEN.write_text(json.dumps(golden, indent=0, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, root = sys.argv[1], Path(sys.argv[2])
    {
        "write": write,
        "record": record,
        "write-corpus": write_corpus,
        "record-corpus": record_corpus,
    }[cmd](root)
