"""Record ``tests/golden/deep_terms.golden.json`` from the Haskell ``uplc``.

Usage::

    python tests/oracle/record_deep_terms.py write <dir>
    # then, with the plutus 1.71.0.0 ``uplc`` (the oracle sidecar image), for
    # every <dir>/<case>.flat:
    #   uplc evaluate -c -i <case>.flat > <case>.out 2> <case>.err; echo $? > <case>.rc
    #   (program 1.1.0 <the .out term>) > <case>.result.uplc
    #   uplc convert -i <case>.result.uplc --of flat -o <case>.result.flat
    # and for every restricting case r in deep_term_cases.RESTRICTING:
    #   uplc evaluate -R <cpu>:<mem> -i <case>.flat > <case>.R.out 2> <case>.R.err; echo $? > <case>.R.rc
    # (tests/oracle/run_deep_terms.sh does all of this in the sidecar image)
    python tests/oracle/record_deep_terms.py record <dir>

``write`` lays out the flat programs of :mod:`deep_term_cases`; ``record``
reads the outputs back. A result is kept as the SHA-256 of the flat encoding
of ``(program 1.1.0 <result>)``: flat drops names, so equal hashes mean
alpha-equivalent results. Each program is pinned by the SHA-256 of its flat
bytes.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import deep_term_cases as cases_module  # noqa: E402

from uplc.flat_encoder import encode_program  # noqa: E402

GOLDEN = Path(__file__).parent.parent / "golden" / "deep_terms.golden.json"
_BUDGET = re.compile(r"CPU budget:\s*(-?\d+)\s*Memory budget:\s*(-?\d+)")
_REMAINING = re.compile(r"cpu:\s*(-?\d+)\s*\|\s*mem:\s*(-?\d+)")


#: The first line of the Haskell error text (``PrettyBy`` of ``MachineError`` and
#: ``CekUserError``) -> the uplc exception class
#: (:mod:`uplc.evaluation_exception`).
HASKELL_ERROR_CLASSES = (
    ("The machine terminated because of an error", "CekEvaluationFailure"),
    ("overspending the budget", "CekOutOfExError"),
    ("'case' over a value of a built-in type failed", "CekCaseBuiltinError"),
    (
        "Attempted to instantiate a non-polymorphic term",
        "NonPolymorphicInstantiationMachineError",
    ),
    ("Attempted to apply a non-function", "NonFunctionalApplicationMachineError"),
    ("Cannot evaluate an open term", "OpenTermEvaluatedMachineError"),
    ("A builtin expected a term argument", "BuiltinTermArgumentExpectedMachineError"),
    ("A builtin received a term argument", "UnexpectedBuiltinTermArgumentMachineError"),
    (
        "A non-constructor/non-builtin value was scrutinized",
        "NonConstrScrutinizedMachineError",
    ),
    ("Case expression missing the branch", "MissingCaseBranchMachineError"),
    # ``UnliftingMachineError``: a structural unlifting error (Exception.hs:117-118).
    ("Could not unlift a value", "UnliftingMachineError"),
)


def haskell_error_class(text: str):
    """The uplc class of a Haskell ``uplc evaluate`` failure, from its error text."""
    for needle, cls in HASKELL_ERROR_CLASSES:
        if needle in text:
            return cls
    raise ValueError(f"unknown Haskell error: {text[:200]!r}")


def failure_record(text: str) -> dict:
    """``uplc evaluate`` prints the error, then the budget spent until it."""
    rec: dict = {"kind": "fail", "error": haskell_error_class(text)}
    m = _BUDGET.search(text)
    if m:
        rec["cpu"], rec["mem"] = int(m.group(1)), int(m.group(2))
    return rec


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for case, gen in cases_module.CASES.items():
        (root / f"{case}.flat").write_bytes(encode_program(gen()))
    (root / "restricting.txt").write_text(
        "".join(
            f"{c} {cpu} {mem}\n" for c, (cpu, mem) in cases_module.RESTRICTING.items()
        )
    )


def record(root: Path) -> None:
    golden: dict = {"uplc": "plutus 1.71.0.0 uplc evaluate", "cases": {}}
    for case, gen in cases_module.CASES.items():
        flat = encode_program(gen())
        assert (root / f"{case}.flat").read_bytes() == flat, case
        entry: dict = {"program_sha256": sha256(flat)}
        rc = int((root / f"{case}.rc").read_text().strip())
        out = (root / f"{case}.out").read_text()
        if rc != 0:
            entry["counting"] = failure_record(out + (root / f"{case}.err").read_text())
        else:
            m = _BUDGET.search(out)
            entry["counting"] = {
                "kind": "ok",
                "cpu": int(m.group(1)),
                "mem": int(m.group(2)),
                "result_flat_sha256": sha256(
                    (root / f"{case}.result.flat").read_bytes()
                ),
            }
        if case in cases_module.RESTRICTING:
            cpu, mem = cases_module.RESTRICTING[case]
            rrc = int((root / f"{case}.R.rc").read_text().strip())
            rout = (root / f"{case}.R.out").read_text() + (
                root / f"{case}.R.err"
            ).read_text()
            rec: dict = {"cpu_limit": cpu, "mem_limit": mem}
            if rrc != 0:
                rec.update(failure_record(rout))
                # In restricting mode uplc prints the remaining budget, not the spent one.
                rec.pop("cpu", None)
                rec.pop("mem", None)
                m = _REMAINING.search(rout)
                if rec["error"] == "CekOutOfExError" and m:
                    rec["remaining"] = [int(m.group(1)), int(m.group(2))]
            else:
                rec["kind"] = "ok"
            entry["restricting"] = rec
        golden["cases"][case] = entry
    GOLDEN.write_text(json.dumps(golden, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](d)
