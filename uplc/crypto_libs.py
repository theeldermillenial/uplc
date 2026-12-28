"""Native cryptography libraries behind the Plutus crypto builtins, loaded at import.

Haskell counterpart: the ``with-crypto`` Cabal flag of ``plutus-core``
(``plutus-core.cabal``, flag ``with-crypto``, default ``True``). With the flag
on, which is how cardano-node is built, the signature-verification and
BLS12-381 builtins are backed by ``cardano-crypto-class``, which links the
system libraries libsodium, libsecp256k1 and libblst. A build that cannot find
them does not link, so a node never runs without them.

uplc mirrors that: importing :mod:`uplc` loads every library and raises
:class:`CryptoLibraryError` (an :class:`ImportError`) when one is missing or
unusable. A missing library can therefore never turn into a script failure at
evaluation time, which would make a valid transaction look invalid.

Libraries and the versions cardano-node 11.2.4 links (its ``flake.lock`` pins
iohk-nix ``cea7b9b1``, whose ``overlays/crypto`` builds these):

* **libsecp256k1 0.3.2** (bitcoin-core/secp256k1 tag ``v0.3.2``, commit
  ``acf5c55ae6a94e5ca847e07def40427547876101``, configured with
  ``--enable-module-recovery``; extrakeys and schnorrsig are on by default in
  0.3.x). Loaded through ``python-secp256k1-cardano`` (``pysecp256k1``), from
  the path in the ``PYSECP_SO`` environment variable, or else the one
  ``ctypes.util.find_library("secp256k1")`` finds. The library has no version
  query, so the import checks the symbols the builtins call, plus
  ``secp256k1_schnorrsig_sign32``: it exists from 0.2.0 on, the first release
  whose ``secp256k1_schnorrsig_verify`` takes a message length (an older
  library would be called with the wrong arguments).
  ``install_secp256k1.sh`` builds the pinned version.
* **libblst 0.3.15** (supranational/blst ``v0.3.15``, commit
  ``6d960cd05d6fe2b5bc9ba161edf0c1a131b87c4c``, built with
  ``-D__BLST_PORTABLE__``). uplc uses ``pyblst``, which compiles in its own
  copy of blst: uplc pins the theeldermillenial/pyblst fork, built from that
  commit in portable mode (PyPI's pyblst compiles in the ``blst`` crate
  0.3.16). The fork reports its blst as ``pyblst.BLST_VERSION``, exposed here
  as :data:`BLST_VERSION`.
* **libsodium** (input-output-hk/libsodium ``dbb48cce``), for Ed25519. uplc
  uses PyNaCl's bundled libsodium; it is a plain import in :mod:`uplc.ast`.

Opt-out: setting ``UPLC_WITHOUT_CRYPTO=1`` before the import mirrors a
``-with-crypto`` build of plutus-core (``PlutusCore.Crypto.Utils.cryptoDisabled``):
uplc imports without libsecp256k1 or pyblst, and the signature-verification
and BLS12-381 builtins raise :class:`CryptoDisabledError` when evaluated. That
error derives from :class:`BaseException`, so the CEK machine does not turn it
into an evaluation failure: it escapes the evaluation, as Haskell's ``error``
does. The flag is for tools that only parse, print or compile scripts. **A node
must never set it**; a node can assert ``not CRYPTO_DISABLED``.
"""

from __future__ import annotations

import os
import types
import typing

__all__ = [
    "CRYPTO_DISABLED",
    "CryptoDisabledError",
    "CryptoLibraryError",
    "OPT_OUT_ENV",
    "BLST_VERSION",
    "SECP256K1_PATH",
    "extrakeys",
    "pyblst",
    "pysecp256k1",
    "require_bls12_381",
    "require_secp256k1",
    "schnorrsig",
]

#: Environment variable that switches the crypto builtins off (see the module docstring).
OPT_OUT_ENV = "UPLC_WITHOUT_CRYPTO"

#: libsecp256k1 symbols the builtins call (directly or through pysecp256k1).
#: ``secp256k1_schnorrsig_sign32`` is the 0.2.0 marker: from that release on,
#: ``secp256k1_schnorrsig_verify`` takes the message length.
_SECP256K1_SYMBOLS = (
    "secp256k1_ec_pubkey_parse",
    "secp256k1_ecdsa_signature_parse_compact",
    "secp256k1_ecdsa_verify",
    "secp256k1_xonly_pubkey_parse",
    "secp256k1_schnorrsig_verify",
    "secp256k1_schnorrsig_sign32",
)

_SECP256K1_HELP = (
    "Install libsecp256k1 0.3.2 (the version cardano-node 11.2.4 links; "
    "install_secp256k1.sh builds it) and set PYSECP_SO to the shared library "
    "path if it is not on the default library search path."
)

_BLST_HELP = "Install pyblst (a dependency of uplc: pip install pyblst)."


class CryptoLibraryError(ImportError):
    """A native library behind the Plutus crypto builtins is missing or unusable."""


class CryptoDisabledError(BaseException):
    """A crypto builtin was evaluated while ``UPLC_WITHOUT_CRYPTO`` is set.

    Mirrors ``PlutusCore.Crypto.Utils.cryptoDisabled``, which calls ``error``.
    It derives from :class:`BaseException` so the machine's
    ``except Exception`` does not record it as an evaluation failure.
    """


def _disabled_message(op: str) -> str:
    # The wording follows PlutusCore.Crypto.Utils.cryptoDisabled.
    return (
        f"uplc was imported with {OPT_OUT_ENV} set, so it has no cryptographic "
        f"support and the builtin {op} cannot be evaluated. Unset {OPT_OUT_ENV} "
        "and install the crypto libraries to evaluate it."
    )


def _disabled_stub(name: str) -> typing.Callable[..., typing.NoReturn]:
    def _raise(*_args, **_kwargs) -> typing.NoReturn:
        raise CryptoDisabledError(_disabled_message(name))

    return _raise


class _Disabled:
    """Stands in for a library under the opt-out: any attribute use raises."""

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, attr: str) -> typing.Any:
        if attr.startswith("__"):
            raise AttributeError(attr)
        raise CryptoDisabledError(_disabled_message(f"{self._name}.{attr}"))


def _disabled_class(name: str) -> type:
    """A placeholder for a pyblst element class: constructing or using it raises."""
    stub = _disabled_stub(name)
    return type(
        name,
        (),
        {
            "__init__": stub,
            "uncompress": staticmethod(stub),
            "hash_to_group": staticmethod(stub),
        },
    )


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() not in ("", "0", "false", "no")


#: True when the import ran with ``UPLC_WITHOUT_CRYPTO`` set. A node must see False.
CRYPTO_DISABLED: bool = _env_flag(OPT_OUT_ENV)


def _load_secp256k1():
    """Import pysecp256k1 with its extrakeys and schnorrsig modules, or raise."""
    try:
        import pysecp256k1 as _secp
        import pysecp256k1.extrakeys as _extrakeys
        import pysecp256k1.schnorrsig as _schnorrsig
    except ImportError as e:
        raise CryptoLibraryError(
            f"libsecp256k1 could not be loaded ({e}). {_SECP256K1_HELP}"
        ) from e
    except RuntimeError as e:
        # pysecp256k1.extrakeys / .schnorrsig raise RuntimeError when the
        # library was built without those modules.
        raise CryptoLibraryError(
            f"libsecp256k1 lacks a module the Plutus builtins need ({e}). "
            f"{_SECP256K1_HELP}"
        ) from e
    lib = _secp.lib
    missing = [s for s in _SECP256K1_SYMBOLS if not hasattr(lib, s)]
    if missing:
        raise CryptoLibraryError(
            f"libsecp256k1 at {getattr(lib, '_name', '?')} lacks {', '.join(missing)}"
            f" (older than 0.2.0, or built without extrakeys/schnorrsig). "
            f"{_SECP256K1_HELP}"
        )
    return _secp, _extrakeys, _schnorrsig, getattr(lib, "_name", None)


def _load_blst():
    try:
        import pyblst as _pyblst
    except ImportError as e:
        raise CryptoLibraryError(
            f"pyblst (blst bindings for BLS12-381) could not be imported ({e}). "
            f"{_BLST_HELP}"
        ) from e
    return _pyblst


pysecp256k1: typing.Any
extrakeys: typing.Any
schnorrsig: typing.Any
pyblst: typing.Any
#: Path of the loaded libsecp256k1 shared library (None under the opt-out).
SECP256K1_PATH: typing.Optional[str] = None
#: The blst release pyblst compiled in, as the pyblst fork reports it ("0.3.15"
#: for the pinned build); None under the opt-out or for a pyblst that does not
#: report it (PyPI's).
BLST_VERSION: typing.Optional[str] = None

if CRYPTO_DISABLED:
    # A -with-crypto build links none of the libraries; neither does this.
    pysecp256k1 = _Disabled("pysecp256k1")
    extrakeys = _Disabled("pysecp256k1.extrakeys")
    schnorrsig = _Disabled("pysecp256k1.schnorrsig")
    pyblst = types.SimpleNamespace(
        BlstP1Element=_disabled_class("BlstP1Element"),
        BlstP2Element=_disabled_class("BlstP2Element"),
        BlstFP12Element=_disabled_class("BlstFP12Element"),
        miller_loop=_disabled_stub("bls12_381_millerLoop"),
        final_verify=_disabled_stub("bls12_381_finalVerify"),
    )
else:
    pysecp256k1, extrakeys, schnorrsig, SECP256K1_PATH = _load_secp256k1()
    pyblst = _load_blst()
    BLST_VERSION = getattr(pyblst, "BLST_VERSION", None)


def require_secp256k1(op: str) -> None:
    """Raise :class:`CryptoDisabledError` if the secp256k1 builtins are switched off.

    Called first by each secp256k1 builtin, before any argument check, as the
    ``-with-crypto`` stubs ignore their arguments.
    """
    if CRYPTO_DISABLED:
        raise CryptoDisabledError(_disabled_message(op))


def require_bls12_381(op: str) -> None:
    """Raise :class:`CryptoDisabledError` if the BLS12-381 builtins are switched off."""
    if CRYPTO_DISABLED:
        raise CryptoDisabledError(_disabled_message(op))
