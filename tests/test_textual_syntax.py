"""uplc reads and prints exactly plutus-core 1.71's textual syntax.

The expected outcome of every case is Haskell's: what ``uplc print`` of plutus
1.71.0.0 (parse with ``UntypedPlutusCore.Parser``, then pretty-print) did with
it, frozen in ``golden/textual_syntax_1.71.0.0.golden.json`` by
``tests/oracle/record_textual_syntax.py`` from the cases in
``tests/oracle/textual_syntax_cases.py``.

* A program Haskell rejects is a ``SyntaxError`` here: the caret types
  ``list<a>``, ``array<a>``, ``pair<a, b>``, a pair written ``[a, b]``, Data
  written as CBOR hex, and lists without commas or with a trailing comma
  (``conList`` is ``sepBy symbol ","``, ``conPair`` is ``inParens``,
  PlutusCore/Parser/Builtin.hs).
* The parser reports input errors as ``SyntaxError``, never with ``assert``,
  so ``python -O`` changes nothing: a child interpreter run with ``-O`` still
  rejects every rejected case and every program of the plutus conformance
  corpus that Haskell's runner rejects (``parse/decode error``).
* A program Haskell accepts parses here to the same program as Haskell's own
  print of it, and uplc's ``dumps`` of it is the recorded text, which Haskell
  accepted and printed as the same program.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from uplc.ast import UPLCDialect
from uplc.tools import dumps, parse

GOLDEN = Path(__file__).parent / "golden" / "textual_syntax_1.71.0.0.golden.json"
_CASES = json.loads(GOLDEN.read_text())["cases"]
_REJECTED = sorted(c for c, v in _CASES.items() if not v["haskell"]["accepted"])
_ACCEPTED = sorted(c for c, v in _CASES.items() if v["haskell"]["accepted"])
CORPUS = Path(__file__).parent / "conformance" / "plutus-1.71.0.0" / "evaluation"

# Run in a child interpreter started with -O (asserts removed). It prints the
# programs it parsed without error, one per line. A free variable is a decode
# error of the Haskell runner (mkCekEvaluator runs deBruijnTerm), so it is
# checked as the conformance tier checks it.
_UNDER_O = """
import sys
from uplc.tools import parse
from uplc.transformer.debrujin_variables import (
    DeBrujinVariableTransformer,
    FreeVariableError,
)
for path in sys.stdin.read().split("\\0"):
    if not path:
        continue
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        DeBrujinVariableTransformer().visit(parse(text))
    except (SyntaxError, FreeVariableError):
        continue
    print(path)
"""


def test_golden_has_both_outcomes():
    assert len(_REJECTED) >= 10 and len(_ACCEPTED) >= 8


@pytest.mark.parametrize("case", _REJECTED)
def test_rejected_as_haskell_does(case):
    with pytest.raises(SyntaxError):
        parse(_CASES[case]["program"])


def test_input_errors_are_not_asserts(tmp_path):
    rejected = []
    for case in _REJECTED:
        f = tmp_path / f"{case}.uplc"
        f.write_text(_CASES[case]["program"], encoding="utf-8")
        rejected.append(str(f))
    for f in sorted(CORPUS.rglob("*.uplc")):
        if f.stem != f.parent.name:
            continue
        expected = (f.parent / f"{f.name}.expected").read_text(encoding="utf-8")
        if expected.strip() == "parse/decode error":
            rejected.append(str(f))
    assert len(rejected) >= len(_REJECTED) + 60
    out = subprocess.run(
        [sys.executable, "-O", "-c", _UNDER_O],
        input="\0".join(rejected),
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.splitlines() == []


@pytest.mark.parametrize("case", _ACCEPTED)
def test_accepted_as_haskell_does(case):
    entry = _CASES[case]
    ours = dumps(parse(entry["program"]))
    # Haskell's pretty-printed form is the same program.
    assert dumps(parse(entry["haskell"]["print"])) == ours
    # uplc prints the recorded text, and Haskell read that text as the same
    # program.
    assert ours == entry["uplc_dumps"]
    assert entry["haskell_of_uplc_dumps"]["accepted"]
    assert dumps(parse(entry["haskell_of_uplc_dumps"]["print"])) == ours


def test_plutus_is_the_only_dialect():
    assert [d.value for d in UPLCDialect] == ["plutus"]
    p = parse(_CASES["pair"]["program"])
    assert dumps(p, UPLCDialect.Plutus) == dumps(p) == dumps(p, "plutus")
    with pytest.raises(ValueError):
        dumps(p, "no-such-dialect")
