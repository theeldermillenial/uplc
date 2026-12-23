"""Boundary programs for the signature-verification builtins.

The conformance corpus already covers short and long keys and signatures and
the BLS12-381 uncompress / hashToGroup boundaries (``too-short``,
``too-long``, ``off-curve``, ``out-of-group``, ``hash-dst-len-255/256``,
``hash-empty-dst``). These cases add what it leaves out, each one a point
where uplc's Python checks or its binding could part from cardano-crypto-class:

* ECDSA: a 65-byte key that libsecp256k1 would parse (the uncompressed form of
  a valid key: ``SECP256K1_ECDSA_PUBKEY_BYTES`` is 33, so Haskell fails), a
  33-byte key with a bad prefix or an x off the curve, r or s equal to the
  group order (``secp256k1_ecdsa_signature_parse_compact`` rejects it, so the
  builtin fails), a high-s signature and r = 0 (both parse, both verify False),
  and 31- or 33-byte message hashes;
* Schnorr: keys with x >= p or off the curve (``secp256k1_xonly_pubkey_parse``
  fails), signatures with r >= p or s >= n (64 bytes, no parse: False), an
  empty and a long message;
* Ed25519: a small-order key, a key off the curve, and s >= L.

Each program is evaluated by the plutus 1.71.0.0 release ``uplc``, which links
libsecp256k1 0.3.2 like cardano-node 11.2.4; see
``record_crypto_boundaries.py``.
"""

from __future__ import annotations

# secp256k1 field prime and group order (SEC 2, section 2.4.1).
P = 2**256 - 2**32 - 977
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141

# Valid vectors from the corpus (verifyEcdsaSecp256k1Signature/test-vector-01,
# verifySchnorrSecp256k1Signature/test-vector-01, verifyEd25519Signature/test-vector-01).
ECDSA_VK = bytes.fromhex(
    "032e433589dce61863199171f4d1e3fa946a5832621fcd29559940a0950f96fb6f"
)
ECDSA_MSG = bytes.fromhex(  # sha2_256 of the empty string
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)
ECDSA_SIG = bytes.fromhex(
    "4941155e2303988a1be97a021fbaf9fe6064d05ea694bc5e89328f297154e5c6"
    "3a2f3e7b5f509294a4c2e22feb697a16b792fabfebe9d0f38403b1c929836b5a"
)
SCHNORR_VK = bytes.fromhex(
    "dff1d77f2a671c5f36183726db2341be58feae1da2deced843240f7b502ba659"
)
SCHNORR_MSG = bytes.fromhex(
    "243f6a8885a308d313198a2e03707344a4093822299f31d0082efa98ec4e6c89"
)
SCHNORR_SIG = bytes.fromhex(
    "6896bd60eeae296db48a229ff71dfe071bde413e6d43f917dc8dcf8c78de3341"
    "8906d11ac976abccb20b091292bff4ea897efcb639ea871cfa95f6de339e4b0a"
)
ED25519_VK = bytes.fromhex(
    "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
)
ED25519_MSG = b""
ED25519_SIG = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
    "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
)
# Ed25519 group order L (RFC 8032, section 5.1).
L = 2**252 + 27742317777372353535851937790883648493


def _be32(x: int) -> bytes:
    return x.to_bytes(32, "big")


def _secp_y(x: int, odd: bool) -> int:
    y = pow((x**3 + 7) % P, (P + 1) // 4, P)
    assert (y * y - (x**3 + 7)) % P == 0
    return y if (y & 1) == odd else P - y


def _secp_x_off_curve() -> int:
    """The smallest x for which x^3 + 7 is not a square mod p."""
    x = 1
    while pow((x**3 + 7) % P, (P - 1) // 2, P) == 1:
        x += 1
    return x


def _program(builtin: str, *args: bytes) -> str:
    term = f"(builtin {builtin})"
    for a in args:
        term = f"[{term} (con bytestring #{a.hex()})]"
    return f"(program 1.0.0 {term})"


def ecdsa_cases() -> dict[str, str]:
    x = int.from_bytes(ECDSA_VK[1:], "big")
    y = _secp_y(x, odd=ECDSA_VK[0] == 3)
    uncompressed = b"\x04" + _be32(x) + _be32(y)
    r = int.from_bytes(ECDSA_SIG[:32], "big")
    s = int.from_bytes(ECDSA_SIG[32:], "big")
    off = _secp_x_off_curve()
    b = "verifyEcdsaSecp256k1Signature"
    cases = {
        "valid": (ECDSA_VK, ECDSA_MSG, ECDSA_SIG),
        "key-65-uncompressed-valid-point": (uncompressed, ECDSA_MSG, ECDSA_SIG),
        "key-65-uncompressed-short-sig": (uncompressed, ECDSA_MSG, ECDSA_SIG[:63]),
        "key-33-prefix-04": (b"\x04" + ECDSA_VK[1:], ECDSA_MSG, ECDSA_SIG),
        "key-33-prefix-00": (b"\x00" + ECDSA_VK[1:], ECDSA_MSG, ECDSA_SIG),
        "key-33-x-off-curve": (b"\x02" + _be32(off), ECDSA_MSG, ECDSA_SIG),
        "key-33-x-ge-p": (b"\x02" + _be32(P), ECDSA_MSG, ECDSA_SIG),
        "key-32": (ECDSA_VK[:32], ECDSA_MSG, ECDSA_SIG),
        "key-34": (ECDSA_VK + b"\x00", ECDSA_MSG, ECDSA_SIG),
        "sig-63": (ECDSA_VK, ECDSA_MSG, ECDSA_SIG[:63]),
        "sig-65": (ECDSA_VK, ECDSA_MSG, ECDSA_SIG + b"\x00"),
        "sig-high-s": (ECDSA_VK, ECDSA_MSG, _be32(r) + _be32(N - s)),
        "sig-r-eq-n": (ECDSA_VK, ECDSA_MSG, _be32(N) + _be32(s)),
        "sig-s-eq-n": (ECDSA_VK, ECDSA_MSG, _be32(r) + _be32(N)),
        "sig-r-zero": (ECDSA_VK, ECDSA_MSG, _be32(0) + _be32(s)),
        "sig-all-ff": (ECDSA_VK, ECDSA_MSG, b"\xff" * 64),
        "msg-31": (ECDSA_VK, ECDSA_MSG[:31], ECDSA_SIG),
        "msg-33": (ECDSA_VK, ECDSA_MSG + b"\x00", ECDSA_SIG),
        "msg-other": (ECDSA_VK, bytes(32), ECDSA_SIG),
        "bad-key-bad-sig-bad-msg": (ECDSA_VK[:32], ECDSA_MSG[:31], ECDSA_SIG[:63]),
    }
    return {f"ecdsa-{k}": _program(b, *v) for k, v in cases.items()}


def schnorr_cases() -> dict[str, str]:
    off = _secp_x_off_curve()
    r = SCHNORR_SIG[:32]
    s = SCHNORR_SIG[32:]
    b = "verifySchnorrSecp256k1Signature"
    cases = {
        "valid": (SCHNORR_VK, SCHNORR_MSG, SCHNORR_SIG),
        "key-31": (SCHNORR_VK[:31], SCHNORR_MSG, SCHNORR_SIG),
        "key-33": (SCHNORR_VK + b"\x00", SCHNORR_MSG, SCHNORR_SIG),
        "key-33-compressed": (b"\x02" + SCHNORR_VK, SCHNORR_MSG, SCHNORR_SIG),
        "key-x-off-curve": (_be32(off), SCHNORR_MSG, SCHNORR_SIG),
        "key-x-ge-p": (_be32(P), SCHNORR_MSG, SCHNORR_SIG),
        "key-all-ff": (b"\xff" * 32, SCHNORR_MSG, SCHNORR_SIG),
        "key-zero": (bytes(32), SCHNORR_MSG, SCHNORR_SIG),
        "sig-63": (SCHNORR_VK, SCHNORR_MSG, SCHNORR_SIG[:63]),
        "sig-65": (SCHNORR_VK, SCHNORR_MSG, SCHNORR_SIG + b"\x00"),
        "sig-r-ge-p": (SCHNORR_VK, SCHNORR_MSG, _be32(P) + s),
        "sig-s-ge-n": (SCHNORR_VK, SCHNORR_MSG, r + _be32(N)),
        "sig-all-ff": (SCHNORR_VK, SCHNORR_MSG, b"\xff" * 64),
        "msg-empty": (SCHNORR_VK, b"", SCHNORR_SIG),
        "msg-100": (SCHNORR_VK, bytes(100), SCHNORR_SIG),
        "msg-31": (SCHNORR_VK, SCHNORR_MSG[:31], SCHNORR_SIG),
        "bad-key-bad-sig": (SCHNORR_VK[:31], SCHNORR_MSG, SCHNORR_SIG[:63]),
    }
    return {f"schnorr-{k}": _program(b, *v) for k, v in cases.items()}


def ed25519_cases() -> dict[str, str]:
    r = ED25519_SIG[:32]
    s = int.from_bytes(ED25519_SIG[32:], "little")
    b = "verifyEd25519Signature"
    identity = (1).to_bytes(32, "little")  # the neutral element, order 1
    # y = 2 is not on the curve (x^2 = (y^2 - 1) / (d y^2 + 1) has no root).
    off_curve = (2).to_bytes(32, "little")
    cases = {
        "valid": (ED25519_VK, ED25519_MSG, ED25519_SIG),
        "key-31": (ED25519_VK[:31], ED25519_MSG, ED25519_SIG),
        "key-33": (ED25519_VK + b"\x00", ED25519_MSG, ED25519_SIG),
        "key-small-order": (identity, ED25519_MSG, ED25519_SIG),
        "key-off-curve": (off_curve, ED25519_MSG, ED25519_SIG),
        "key-zero": (bytes(32), ED25519_MSG, ED25519_SIG),
        "sig-63": (ED25519_VK, ED25519_MSG, ED25519_SIG[:63]),
        "sig-65": (ED25519_VK, ED25519_MSG, ED25519_SIG + b"\x00"),
        "sig-s-plus-l": (ED25519_VK, ED25519_MSG, r + (s + L).to_bytes(32, "little")),
        "sig-zero": (ED25519_VK, ED25519_MSG, bytes(64)),
        "msg-other": (ED25519_VK, b"\x00", ED25519_SIG),
        "bad-key-bad-sig": (ED25519_VK[:31], ED25519_MSG, ED25519_SIG[:63]),
    }
    return {f"ed25519-{k}": _program(b, *v) for k, v in cases.items()}


def crypto_boundary_cases() -> dict[str, str]:
    return {**ecdsa_cases(), **schnorr_cases(), **ed25519_cases()}
