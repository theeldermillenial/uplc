# Ported from SteelSwap/vibe-node (#182,
# packages/vibe-cardano/src/vibe/cardano/testing/plutus_data_oracle.py@d537438);
# released under the MIT licence by the copyright holder for inclusion in uplc.
"""Boundary cases for ``PlutusCore.Data`` CBOR, answered by the plutus 1.71 ``uplc`` executable.

Each case was evaluated by the Haskell ``uplc`` 1.71.0.0 as the program
``[(builtin serialiseData) (con data X)]``:

* **decode cases** splice raw CBOR bytes in as the flat-encoded ``data``
  constant, so ``uplc`` runs Haskell's ``decodeData`` on them (through
  ``FlatViaSerialise``, plutus-core ``Codec/Extras/FlatViaSerialise.hs:32-40``).
  A rejection is a flat decode error; an acceptance returns
  ``encodeData (decodeData X)``.
* **encode cases** give the value in UPLC text, so ``uplc`` returns
  ``encodeData`` of it.

The answers are recorded in ``data_oracle_1.71.0.0.json`` (with ``memoryUsage``
read off ``equalsData`` CPU budgets); the tests compare uplc against them
without needing Haskell.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

from uplc.ast import PlutusByteString as B
from uplc.ast import PlutusConstr
from uplc.ast import PlutusData as Data
from uplc.ast import PlutusInteger as I
from uplc.ast import PlutusList, PlutusMap
from uplc.data_codec import DataDecodeError, decode_data, decode_data_at, encode_data


def Constr(tag, fields):
    return PlutusConstr(tag, list(fields))


def List(items):
    return PlutusList(list(items))


def Map(entries):
    return PlutusMap(tuple(entries))


W64 = (1 << 64) - 1


@dataclass(frozen=True)
class DecodeCase:
    """Raw CBOR fed to ``decodeData``; ``why`` cites the Haskell rule it probes."""

    name: str
    build: Callable[[], bytes]
    why: str


@dataclass(frozen=True)
class EncodeCase:
    """A ``Data`` value fed to ``encodeData``."""

    name: str
    build: Callable[[], Data]
    why: str


def _hex(h: str) -> Callable[[], bytes]:
    raw = bytes.fromhex(h.replace(" ", ""))
    return lambda: raw


def _nest(open_: bytes, leaf: bytes, close: bytes, depth: int) -> Callable[[], bytes]:
    return lambda: open_ * depth + leaf + close * depth


DECODE_CASES: tuple[DecodeCase, ...] = (
    # --- the 64-byte limit (Data.hs:88-143, decodeBoundedBytes :261-266) ---
    DecodeCase(
        "bytes_64_definite", _hex("5840" + "ab" * 64), "64 bytes definite: allowed"
    ),
    DecodeCase(
        "bytes_65_definite", _hex("5841" + "ab" * 65), "65 bytes definite: rejected"
    ),
    DecodeCase(
        "bytes_65_chunked", _hex("5f5840" + "ab" * 64 + "41ab" + "ff"), "indef 64+1"
    ),
    DecodeCase(
        "bytes_indef_65_chunk", _hex("5f5841" + "ab" * 65 + "ff"), "chunk over 64"
    ),
    DecodeCase("bytes_indef_empty", _hex("5fff"), "no chunks"),
    DecodeCase("bytes_indef_empty_chunks", _hex("5f4040ff"), "empty chunks"),
    DecodeCase("bytes_indef_nested", _hex("5f5f4100ffff"), "nested indef chunk"),
    DecodeCase("bytes_indef_text_chunk", _hex("5f6161ff"), "text chunk in bytes"),
    DecodeCase(
        "bytes_8byte_len_head", _hex("5b0000000000000001ab"), "8-byte length head"
    ),
    # --- integers (decodeData :212-218, decodeBoundedBigInteger :232-245) ---
    DecodeCase("uint_max_w64", _hex("1b" + "ff" * 8), "2^64-1 as uint"),
    DecodeCase("nint_min_w64", _hex("3b" + "ff" * 8), "-2^64 as nint"),
    DecodeCase("uint_noncanonical", _hex("1805"), "5 with a 1-byte argument"),
    DecodeCase(
        "uint_noncanonical_8", _hex("1b0000000000000005"), "5 with an 8-byte argument"
    ),
    DecodeCase("bignum_2_64", _hex("c249010000000000000000"), "tag 2 bignum 2^64"),
    DecodeCase(
        "bignum_neg_2_64_plus_1", _hex("c349010000000000000000"), "tag 3 -(2^64+1)"
    ),
    DecodeCase("bignum_small", _hex("c24101"), "small value as a bignum"),
    DecodeCase("bignum_w64_max", _hex("c248" + "ff" * 8), "2^64-1 as a bignum"),
    DecodeCase(
        "bignum_leading_zeros", _hex("c24a0001" + "00" * 8), "leading zero bytes"
    ),
    DecodeCase("bignum_empty", _hex("c240"), "empty bignum payload"),
    DecodeCase("bignum_neg_empty", _hex("c340"), "empty tag 3 payload"),
    DecodeCase(
        "bignum_65_definite", _hex("c25841" + "01" * 65), "bignum payload over 64"
    ),
    DecodeCase(
        "bignum_65_chunked", _hex("c25f5840" + "01" * 64 + "4101ff"), "chunked bignum"
    ),
    DecodeCase("bignum_long_tag_head", _hex("d8024101"), "tag 2 with a 2-byte head"),
    DecodeCase("bignum_not_bytes", _hex("c201"), "bignum over a uint"),
    DecodeCase("bignum_text", _hex("c26101"), "bignum over text"),
    # --- constructor tags (decodeConstr :286-307) ---
    DecodeCase("constr_121", _hex("d87980"), "tag 121 -> 0"),
    DecodeCase("constr_127", _hex("d87f80"), "tag 127 -> 6"),
    DecodeCase("constr_120", _hex("d87880"), "tag 120 unrecognized"),
    DecodeCase("constr_128", _hex("d88080"), "tag 128 unrecognized"),
    DecodeCase("constr_1280", _hex("d9050080"), "tag 1280 -> 7"),
    DecodeCase("constr_1400", _hex("d9057880"), "tag 1400 -> 127"),
    DecodeCase("constr_1401", _hex("d9057980"), "tag 1401 unrecognized"),
    DecodeCase("constr_1279", _hex("d904ff80"), "tag 1279 unrecognized"),
    DecodeCase("constr_121_noncanonical", _hex("d9007980"), "tag 121, 2-byte head"),
    DecodeCase(
        "constr_121_8byte_head", _hex("db000000000000007980"), "tag 121, 8-byte head"
    ),
    DecodeCase("constr_indef_empty", _hex("d8799fff"), "indefinite empty fields"),
    DecodeCase("constr_fields_map", _hex("d879a0"), "fields must be a list"),
    DecodeCase("constr_fields_int", _hex("d87900"), "fields must be a list"),
    DecodeCase("tag_24", _hex("d8184100"), "tag 24 unrecognized"),
    DecodeCase("tag_258", _hex("d9010280"), "tag 258 unrecognized"),
    DecodeCase("tag_0_inline", _hex("c080"), "tag 0 unrecognized"),
    DecodeCase("tag_102_zero", _hex("d866820080"), "102 [0, []]"),
    DecodeCase(
        "tag_102_w64_max", _hex("d866821b" + "ff" * 8 + "80"), "102 [2^64-1, []]"
    ),
    DecodeCase(
        "tag_102_small_noncanon", _hex("d866821b000000000000000780"), "102 [7, []]"
    ),
    DecodeCase(
        "tag_102_bignum", _hex("d86682c24901" + "00" * 8 + "80"), "102 bignum tag"
    ),
    DecodeCase("tag_102_negative", _hex("d866822080"), "102 negative tag"),
    DecodeCase("tag_102_len3", _hex("d86683008000"), "102 outer length 3"),
    DecodeCase("tag_102_len1", _hex("d8668100"), "102 outer length 1"),
    DecodeCase("tag_102_indef", _hex("d8669f0080ff"), "102 indefinite outer"),
    DecodeCase(
        "tag_102_indef_extra", _hex("d8669f008000ff"), "102 indef outer, 3 items"
    ),
    DecodeCase("tag_102_map_outer", _hex("d866a10080"), "102 outer must be a list"),
    DecodeCase("tag_102_fields_indef", _hex("d866820a9f00ff"), "102 indefinite fields"),
    # --- lists and maps (decodeList :268-275, decodeMap :277-283) ---
    DecodeCase("list_definite", _hex("820001"), "definite list"),
    DecodeCase("list_indef", _hex("9f0001ff"), "indefinite list"),
    DecodeCase("list_noncanonical_len", _hex("99000100"), "2-byte length head"),
    DecodeCase("list_huge_len", _hex("9b" + "ff" * 8), "length beyond input"),
    DecodeCase("list_truncated", _hex("8200"), "one item short"),
    DecodeCase("map_definite", _hex("a10001"), "definite map"),
    DecodeCase("map_indef", _hex("bf0001ff"), "indefinite map"),
    DecodeCase("map_dup_keys", _hex("a200000001"), "duplicate keys kept"),
    DecodeCase("map_unsorted_keys", _hex("a2 0100 0000"), "unsorted keys kept"),
    DecodeCase(
        "map_indef_break_after_key", _hex("bf00ff"), "break where a value is due"
    ),
    DecodeCase("map_noncanonical_len", _hex("b900010001"), "2-byte length head"),
    # --- other token types (decodeData :230) ---
    DecodeCase("text", _hex("6161"), "text string"),
    DecodeCase("text_indef", _hex("7fff"), "indefinite text string"),
    DecodeCase("false", _hex("f4"), "bool"),
    DecodeCase("null", _hex("f6"), "null"),
    DecodeCase("undefined", _hex("f7"), "undefined"),
    DecodeCase("simple", _hex("e0"), "simple value"),
    DecodeCase("half_float", _hex("f90000"), "float16"),
    DecodeCase("double", _hex("fb0000000000000000"), "float64"),
    DecodeCase("break", _hex("ff"), "stray break"),
    DecodeCase("invalid_uint_ai28", _hex("1c"), "reserved additional info"),
    DecodeCase("empty_input", _hex(""), "no bytes"),
    DecodeCase("truncated_bytes", _hex("5841ab"), "length beyond input"),
    DecodeCase(
        "trailing_byte", _hex("0000"), "a byte after the value (deserialiseOrFail)"
    ),
    # --- depth (no recursion limit in Haskell) ---
    DecodeCase(
        "deep_indef_list_100k", _nest(b"\x9f", b"\x00", b"\xff", 100_000), "depth"
    ),
    DecodeCase(
        "deep_definite_list_100k", _nest(b"\x81", b"\x00", b"", 100_000), "depth"
    ),
    DecodeCase(
        "deep_constr_100k", _nest(b"\xd8\x79\x9f", b"\x00", b"\xff", 100_000), "depth"
    ),
    DecodeCase(
        "deep_map_value_100k", _nest(b"\xa1\x00", b"\x00", b"", 100_000), "depth"
    ),
)


def _deep(depth: int) -> Data:
    d: Data = I(0)
    for _ in range(depth):
        d = List((d,))
    return d


ENCODE_CASES: tuple[EncodeCase, ...] = (
    EncodeCase("b_0", lambda: B(b""), "encodeBs"),
    EncodeCase("b_64", lambda: B(b"\xab" * 64), "encodeBs: <= 64 definite"),
    EncodeCase("b_65", lambda: B(b"\xab" * 65), "encodeBs: 64-byte chunks"),
    EncodeCase("b_128", lambda: B(bytes(range(128))), "two full chunks"),
    EncodeCase("b_129", lambda: B(bytes(range(129))), "two chunks and one byte"),
    EncodeCase("i_0", lambda: I(0), "encodeInteger"),
    EncodeCase("i_23_24", lambda: List((I(23), I(24), I(-24), I(-25))), "head widths"),
    EncodeCase("i_w64_max", lambda: I(W64), "2^64-1: uint"),
    EncodeCase("i_2_64", lambda: I(W64 + 1), "2^64: bignum"),
    EncodeCase("i_2_64_plus_1", lambda: I(W64 + 2), "2^64+1"),
    EncodeCase("i_neg_2_64", lambda: I(-W64 - 1), "-2^64: nint"),
    EncodeCase("i_neg_2_64_minus_1", lambda: I(-W64 - 2), "-(2^64+1): bignum"),
    EncodeCase("i_2_512", lambda: I(1 << 512), "65-byte bignum payload: chunked"),
    EncodeCase("i_neg_2_520", lambda: I(-(1 << 520)), "66-byte negative payload"),
    EncodeCase("i_2_1024", lambda: I((1 << 1024) - 1), "128-byte payload"),
    EncodeCase(
        "constr_0_6_7", lambda: List(tuple(Constr(i, ()) for i in (0, 6, 7))), "tags"
    ),
    EncodeCase(
        "constr_127_128", lambda: List((Constr(127, ()), Constr(128, ()))), "tags"
    ),
    EncodeCase("constr_w64_max", lambda: Constr(W64, (I(1),)), "102 form, Word64"),
    EncodeCase("constr_2_64", lambda: Constr(W64 + 1, ()), "102 form, soft failure"),
    EncodeCase("constr_neg_1", lambda: Constr(-1, (I(0),)), "102 form, negative"),
    EncodeCase("constr_2_600", lambda: Constr(1 << 600, ()), "102 form, big bignum"),
    EncodeCase(
        "list_empty_and_one", lambda: List((List(()), List((I(1),)))), "list forms"
    ),
    EncodeCase("map_empty", lambda: Map(()), "definite empty map"),
    EncodeCase(
        "map_dup_keys",
        lambda: Map(((I(1), I(2)), (I(1), I(3)), (I(0), B(b"")))),
        "dups",
    ),
    EncodeCase(
        "map_24_entries", lambda: Map(tuple((I(i), I(i)) for i in range(24))), "len 24"
    ),
    EncodeCase("deep_list_100k", lambda: _deep(100_000), "depth"),
)


def as_answer(serialised: bytes) -> dict:
    """An accepted case's answer: the ``serialiseData`` output (hex only when short)."""
    ans: dict = {
        "serialised_sha256": hashlib.sha256(serialised).hexdigest(),
        "length": len(serialised),
    }
    if len(serialised) <= 512:
        ans["serialised_hex"] = serialised.hex()
    return ans


def uplc_decode_answer(case: DecodeCase) -> dict:
    """The answer uplc gives to a decode case, in the oracle's terms.

    The oracle decodes a flat ``data`` constant with ``deserialiseOrFail``,
    which ignores bytes after the value (the ``trailing_byte`` case records
    this), so that case is compared with :func:`decode_data_at`; all others
    use the ledger's full-input :func:`decode_data`.
    """
    cbor = case.build()
    try:
        value = (
            decode_data_at(cbor)[0]
            if case.name == "trailing_byte"
            else decode_data(cbor)
        )
    except DataDecodeError:
        return {"error_class": "decode"}
    return as_answer(encode_data(value))


def uplc_encode_answer(case: EncodeCase) -> dict:
    """The answer uplc gives to an encode case."""
    return as_answer(encode_data(case.build()))


#: Baseline for :func:`ask_memory_cpu`: ``memoryUsage (I 0)`` is 4 + 1 = 5.
MEMORY_BASELINE = I(0)
MEMORY_BASELINE_USAGE = 5
