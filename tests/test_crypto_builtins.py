"""The crypto builtins: boundaries against Haskell, and fail-fast library loading.

Boundaries: ``tests/golden/crypto_boundaries.golden.json`` holds what the plutus
1.71.0.0 release ``uplc`` (linking libsecp256k1 0.3.2, as cardano-node 11.2.4
does) gives for the programs of ``tests/oracle/crypto_boundary_cases.py``;
``tests/oracle/record_crypto_boundaries.py`` records it. uplc must give the
same result or failure, and on success the same budget, under semantics
variants E and G with their cost models.

Library loading (``uplc.crypto_libs``): a missing or unusable libsecp256k1 or
pyblst fails ``import uplc`` with ``CryptoLibraryError``, never a script
failure at evaluation time; ``UPLC_WITHOUT_CRYPTO=1`` mirrors plutus-core's
``-with-crypto`` build, whose crypto builtins raise instead of failing. These
run in subprocesses, as the libraries are loaded once per interpreter.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from uplc import crypto_libs
from uplc.cost_model import (
    Budget,
    builtin_cost_model_for_variant,
    cek_machine_cost_model_for_variant,
)
from uplc.semantics import BuiltinSemanticsVariant as V
from uplc.tools import dumps, eval as uplc_eval, parse

sys.path.insert(0, str(Path(__file__).parent / "oracle"))
import crypto_boundary_cases as cases_module  # noqa: E402

GOLDEN = json.loads(
    (Path(__file__).parent / "golden" / "crypto_boundaries.golden.json").read_text()
)
PROGRAMS = cases_module.crypto_boundary_cases()
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)
REPO = Path(__file__).parent.parent


def _normalize(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", text))


def test_golden_programs_are_current() -> None:
    assert set(GOLDEN) == set(PROGRAMS)
    for case, entry in GOLDEN.items():
        sha = hashlib.sha256((PROGRAMS[case] + "\n").encode()).hexdigest()
        assert entry["program_sha256"] == sha, case


def _boundary_params():
    for case in sorted(GOLDEN):
        for v in GOLDEN[case]["variants"]:
            yield pytest.param(case, v, id=f"{case}::{v}")


@pytest.mark.parametrize("case,variant", list(_boundary_params()))
def test_boundary_against_haskell(case: str, variant: str) -> None:
    expected = GOLDEN[case]["variants"][variant]
    semvar = V[variant]
    res = uplc_eval(
        parse(PROGRAMS[case]),
        budget=UNLIMITED,
        semantics_variant=semvar,
        builtin_cost_model=builtin_cost_model_for_variant(semvar),
        cek_machine_cost_model=cek_machine_cost_model_for_variant(semvar),
    )
    if expected["kind"] == "fail":
        # A builtin failure is a RuntimeError (the machine wraps the builtin's
        # error); anything else would be a uplc bug, not a script failure.
        assert isinstance(res.result, RuntimeError), res.result
        return
    assert not isinstance(res.result, Exception), f"uplc failed: {res.result!r}"
    assert _normalize(dumps(res.result)) == expected["result"]
    assert (res.cost.cpu, res.cost.memory) == (expected["cpu"], expected["mem"])


def test_crypto_is_enabled_in_this_process() -> None:
    """The test suite itself runs with every crypto library loaded."""
    assert not crypto_libs.CRYPTO_DISABLED
    assert crypto_libs.SECP256K1_PATH


def test_pyblst_is_the_blst_0_3_15_build() -> None:
    """pyblst compiles in the blst cardano-node 11.2.4 links: v0.3.15, commit
    6d960cd0 (cardano-node 11.2.4 flake.lock, root iohkNix -> iohkNix_2 ->
    blst_2), as the pinned pyblst fork build reports."""
    assert crypto_libs.BLST_VERSION == "0.3.15"
    assert crypto_libs.pyblst.BLST_COMMIT == "6d960cd05d6fe2b5bc9ba161edf0c1a131b87c4c"


# --- fail-fast loading, in subprocesses -------------------------------------------


def _run(code: str, **env: str) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if k != crypto_libs.OPT_OUT_ENV}
    full_env.update(env)
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=REPO,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=120,
    )


#: Makes ``import pyblst`` fail, as when the package is not installed.
_BLOCK_PYBLST = "import sys; sys.modules['pyblst'] = None\n"

#: Makes ``import pysecp256k1.schnorrsig`` raise RuntimeError, as pysecp256k1
#: does when libsecp256k1 was built without the schnorrsig module.
_NO_SCHNORRSIG = """
import importlib.abc, sys
class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == "pysecp256k1.schnorrsig":
            raise RuntimeError("secp256k1 is not compiled with module 'schnorrsig'")
sys.meta_path.insert(0, _Finder())
"""


def _assert_import_fails(proc: subprocess.CompletedProcess, *needles: str) -> None:
    assert proc.returncode != 0, proc.stdout
    assert "CryptoLibraryError" in proc.stderr, proc.stderr
    for needle in needles:
        assert needle in proc.stderr, proc.stderr


def test_missing_libsecp256k1_fails_import() -> None:
    proc = _run("import uplc", PYSECP_SO="/nonexistent/libsecp256k1.so")
    _assert_import_fails(proc, "libsecp256k1 could not be loaded", "0.3.2")


def test_missing_libsecp256k1_fails_import_of_uplc_ast() -> None:
    # Importing a submodule directly fails the same way: no half-imported state.
    proc = _run("import uplc.ast", PYSECP_SO="/nonexistent/libsecp256k1.so")
    _assert_import_fails(proc, "libsecp256k1 could not be loaded")


def test_libsecp256k1_without_schnorrsig_fails_import() -> None:
    proc = _run(_NO_SCHNORRSIG + "import uplc\n")
    _assert_import_fails(proc, "lacks a module", "schnorrsig")


def test_libsecp256k1_without_needed_symbols_fails_import() -> None:
    # A library older than 0.2.0 lacks secp256k1_schnorrsig_sign32 (and its
    # secp256k1_schnorrsig_verify takes no message length).
    code = """
    import types, pysecp256k1, pysecp256k1.extrakeys, pysecp256k1.schnorrsig
    real = pysecp256k1.lib
    class Old:
        _name = "old-libsecp256k1"
        def __getattr__(self, name):
            if name == "secp256k1_schnorrsig_sign32":
                raise AttributeError(name)
            return getattr(real, name)
    pysecp256k1.lib = Old()
    import uplc
    """
    proc = _run(code)
    _assert_import_fails(proc, "secp256k1_schnorrsig_sign32", "old-libsecp256k1")


def test_missing_pyblst_fails_import() -> None:
    proc = _run(_BLOCK_PYBLST + "import uplc\n")
    _assert_import_fails(proc, "pyblst")


# --- the opt-out (UPLC_WITHOUT_CRYPTO), mirroring a -with-crypto build -------------

_OPT_OUT_EVAL = """
from uplc import crypto_libs
from uplc.tools import dumps, eval as uplc_eval, parse
assert crypto_libs.CRYPTO_DISABLED
def run(src):
    try:
        res = uplc_eval(parse(src))
    except crypto_libs.CryptoDisabledError as e:
        return "disabled: " + str(e)
    if isinstance(res.result, Exception):
        return "failure: " + repr(res.result)
    return "result: " + dumps(res.result)
"""


def _opt_out_run(code: str) -> subprocess.CompletedProcess:
    # Neither library is available: the opt-out must not need them.
    return _run(
        _BLOCK_PYBLST + _OPT_OUT_EVAL + textwrap.dedent(code),
        PYSECP_SO="/nonexistent/libsecp256k1.so",
        **{crypto_libs.OPT_OUT_ENV: "1"},
    )


def test_opt_out_imports_without_libraries_and_hashes_still_work() -> None:
    proc = _opt_out_run(
        """
        print(run('(program 1.0.0 [(builtin sha2_256) (con bytestring #)])'))
        """
    )
    assert proc.returncode == 0, proc.stderr
    assert "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" in (
        proc.stdout
    )


@pytest.mark.parametrize(
    "case",
    [
        "ecdsa-valid",
        # The -with-crypto stubs ignore their arguments: a wrong size raises
        # too, rather than failing the script.
        "ecdsa-key-65-uncompressed-valid-point",
        "schnorr-valid",
        "schnorr-key-31",
    ],
)
def test_opt_out_secp256k1_builtins_raise_not_fail(case: str) -> None:
    proc = _opt_out_run(f"print(run({PROGRAMS[case]!r}))")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("disabled: "), proc.stdout
    assert crypto_libs.OPT_OUT_ENV in proc.stdout


@pytest.mark.parametrize(
    "program",
    [
        "(program 1.0.0 [(builtin bls12_381_G1_uncompress) (con bytestring #c0"
        + "00" * 47
        + ")])",
        "(program 1.0.0 [(builtin bls12_381_G2_uncompress) (con bytestring #)])",
        "(program 1.0.0 [[(builtin bls12_381_G1_hashToGroup) (con bytestring #)]"
        " (con bytestring #)])",
    ],
)
def test_opt_out_bls_builtins_raise_not_fail(program: str) -> None:
    proc = _opt_out_run(f"print(run({program!r}))")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("disabled: "), proc.stdout


def test_opt_out_is_off_unless_set() -> None:
    for value in ("", "0", "false", "no"):
        proc = _run(
            "from uplc import crypto_libs; print(crypto_libs.CRYPTO_DISABLED)",
            **{crypto_libs.OPT_OUT_ENV: value},
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "False", value
