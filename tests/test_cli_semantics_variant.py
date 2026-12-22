"""``uplc eval --semantics-variant`` against Haskell's ``uplc evaluate -S``.

The expected verdicts and budgets were recorded with the plutus 1.71.0.0
release ``uplc`` (``uplc evaluate -c -S <variant> -i <file>``). Each program
succeeds under variant C, the variant the optimiser's constant folding
evaluates with, so the CLI must not fold it before evaluating it under the
requested variant.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

# 2^262143 does not fit the 32768-byte integer bound of variants D and E.
_ADD_BIG = "(program 1.1.0 [[(builtin addInteger) (con integer {})] (con integer 0)])"
# A 65537-byte bytestring is over the bound of variants D to G.
_APPEND_BIG = (
    "(program 1.1.0 [[(builtin appendByteString) (con bytestring #{})]"
    " (con bytestring #)])"
)
_ROTATE = (
    "(program 1.1.0 [[(builtin rotateByteString) (con bytestring #0102)]"
    " (con integer -3)])"
)


def _add_big() -> str:
    # str() of 2^262143 exceeds Python's default int-to-str digit limit.
    limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(0)
    try:
        return _ADD_BIG.format(str(2**262143))
    finally:
        sys.set_int_max_str_digits(limit)


# (name, program factory, variant, extra CLI args, expected)
# expected is None for a failure, else (cpu, memory, result or None).
CASES = [
    ("add-big-D", _add_big, "D", [], None),
    ("add-big-D-O3", _add_big, "D", ["-O", "3"], None),
    ("add-big-E", _add_big, "E", [], None),
    ("add-big-G", _add_big, "G", [], (1901208, 4697, None)),
    ("append-big-G", lambda: _APPEND_BIG.format("00" * 65537), "G", [], None),
    (
        "append-big-C",
        lambda: _APPEND_BIG.format("00" * 65537),
        "C",
        [],
        (1498662, 8794, None),
    ),
    ("rotate-G", lambda: _ROTATE, "G", [], (248291, 601, "(con bytestring #4020)")),
]


@pytest.mark.parametrize(
    "make_program, variant, extra, expected",
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_eval_semantics_variant_matches_haskell(
    tmp_path: Path, make_program, variant, extra, expected
) -> None:
    src = tmp_path / "program.uplc"
    src.write_text(make_program() + "\n")
    proc = subprocess.run(
        [sys.executable, "-m", "uplc", "eval", str(src), "--semantics-variant", variant]
        + extra,
        capture_output=True,
        text=True,
        check=True,
    )
    out = proc.stdout
    if expected is None:
        assert "-----ERROR-------" in out, out[-2000:]
        assert "-----SUCCESS-----" not in out
        return
    cpu, mem, result = expected
    assert "-----SUCCESS-----" in out, out[-2000:]
    assert re.search(rf"^CPU: {cpu}$", out, re.M), out[-2000:]
    assert re.search(rf"^Memory: {mem}$", out, re.M), out[-2000:]
    if result is not None:
        assert out.rstrip().endswith(result)
