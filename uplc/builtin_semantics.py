"""The parts of a builtin's meaning that depend on the semantics variant.

``toBuiltinMeaning semvar fun`` (plutus-core 1.71.0.0,
plutus-core/plutus-core/src/PlutusCore/Default/Builtins.hs, written ``Builtins.hs``
below) picks, per variant, the Haskell types a builtin's arguments are unlifted
to and the measure each argument is costed by. Unlifting happens when the
builtin is saturated (deferred unlifting, PlutusCore/Builtin/Meaning.hs:231-237)
and a failed unlifting is an evaluation failure. This module holds the
variant-dependent unlifting checks, argument measures and denotations;
:data:`uplc.ast.BuiltInFunEvalMap` holds the denotations every variant shares.

The checks are the ``ReadKnownIn`` instances of the argument types:

* ``CInteger`` (D and E): ``[-2^262143, 2^262143 - 1]``
  (PlutusCore/Default/Universe.hs:904-916);
* ``CByteString`` (D to G): at most 65536 bytes (Universe.hs:929-939);
* ``Int``: the Int64 range (``readKnown`` through ``fromIntegral``-checked
  ``Integer`` narrowing, Universe.hs ``ReadKnownIn ... Int``);
* ``Word8``: ``[0, 255]``; ``Word64``: ``[0, 2^64 - 1]``.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from .ast import (
    AST,
    BuiltInFun,
    BuiltinBLS12381G1Element,
    BuiltinBLS12381G2Element,
    BuiltinByteString,
    BuiltinInteger,
    BuiltinString,
)
from .semantics import (
    MAX_BOUND_BYTESTRING,
    MAX_BOUND_INTEGER,
    MIN_BOUND_INTEGER,
    BuiltinSemanticsVariant,
    consbytestring_reduces_modulo_256,
    ensurable_byte_string,
    ensurable_integer,
    strings_costed_by_byte_length,
)

__all__ = [
    "check_unlifting",
    "variant_measures",
    "variant_denotation",
]

INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1
WORD64_MAX = 2**64 - 1
#: ``Bitwise.maximumInputLength`` (PlutusCore/Bitwise.hs:81-82), the bound
#: ``writeBits`` checks in variants D to G (Builtins.hs:2217-2235).
WRITE_BITS_MAXIMUM_INPUT_LENGTH = 4096
#: ``msmScalarOutOfBounds`` (PlutusCore/Crypto/BLS12_381/Bounds.hs:16-23): the
#: bound ``scalarMulE`` checks (Crypto/BLS12_381/G1.hs:124-128, G2.hs likewise).
_SCALAR_MIN = -(2**4095)
_SCALAR_MAX = 2**4095 - 1


class UnliftingError(RuntimeError):
    """An argument does not unlift to the type the denotation expects (an evaluation failure)."""


def _cinteger(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (
        MIN_BOUND_INTEGER <= arg.value <= MAX_BOUND_INTEGER
    ):
        raise UnliftingError("Integer out of bounds")


def _cbytestring(arg: AST) -> None:
    if isinstance(arg, BuiltinByteString) and len(arg.value) > MAX_BOUND_BYTESTRING:
        raise UnliftingError("ByteString overflow")


def _int(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (INT64_MIN <= arg.value <= INT64_MAX):
        raise UnliftingError(f"{arg.value} is not within the bounds of Int")


def _word64(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (0 <= arg.value <= WORD64_MAX):
        raise UnliftingError(f"{arg.value} is not within the bounds of Word64")


def _word8(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (0 <= arg.value <= 255):
        raise UnliftingError(f"{arg.value} is not within the bounds of Word8")


def _bls_scalar(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (
        _SCALAR_MIN <= arg.value <= _SCALAR_MAX
    ):
        raise UnliftingError("Scalar exceeds 512-byte bound for scalarMul")


def _write_bits_input(arg: AST) -> None:
    if (
        isinstance(arg, BuiltinByteString)
        and len(arg.value) > WRITE_BITS_MAXIMUM_INPUT_LENGTH
    ):
        raise UnliftingError(
            f"writeBits: input too long (maximum is {WRITE_BITS_MAXIMUM_INPUT_LENGTH} bytes)"
        )


Check = Callable[[AST], None]
_F = BuiltInFun

#: Arguments that are ``Int`` in every variant (Builtins.hs:1321-1362, 2202-2216).
_INT_ARGS_ALL: Dict[BuiltInFun, Tuple[int, ...]] = {
    _F.SliceByteString: (0, 1),
    _F.IndexByteString: (1,),
    _F.ReadBit: (1,),
}

#: ``CInteger`` arguments in variants D and E (Builtins.hs:1102-1243, 1270-1276).
_CINTEGER_ARGS: Dict[BuiltInFun, Tuple[int, ...]] = {
    _F.AddInteger: (0, 1),
    _F.SubtractInteger: (0, 1),
    _F.MultiplyInteger: (0, 1),
    _F.DivideInteger: (0, 1),
    _F.QuotientInteger: (0, 1),
    _F.RemainderInteger: (0, 1),
    _F.ModInteger: (0, 1),
    _F.LessThanInteger: (0, 1),
    _F.LessThanEqualsInteger: (0, 1),
}

#: ``CByteString`` arguments in variants D to G (Builtins.hs:1245-2330).
_CBYTESTRING_ARGS: Dict[BuiltInFun, Tuple[int, ...]] = {
    _F.AppendByteString: (0, 1),
    _F.ConsByteString: (1,),
    _F.SliceByteString: (2,),
    _F.IndexByteString: (0,),
    _F.EqualsByteString: (0, 1),
    _F.LessThanByteString: (0, 1),
    _F.LessThanEqualsByteString: (0, 1),
    _F.Sha2_256: (0,),
    _F.Sha3_256: (0,),
    _F.Blake2b_256: (0,),
    _F.VerifyEd25519Signature: (1,),
    _F.VerifySchnorrSecp256k1Signature: (1,),
    _F.DecodeUtf8: (0,),
    _F.Bls12_381_G1_HashToGroup: (0,),
    _F.Bls12_381_G2_HashToGroup: (0,),
    _F.Keccak_256: (0,),
    _F.Blake2b_224: (0,),
    _F.ByteStringToInteger: (1,),
    _F.AndByteString: (1, 2),
    _F.OrByteString: (1, 2),
    _F.XorByteString: (1, 2),
    _F.ComplementByteString: (0,),
    _F.ReadBit: (0,),
    _F.CountSetBits: (0,),
    _F.FindFirstSetBit: (0,),
    _F.Ripemd_160: (0,),
}

#: Other checks in variants D to G.
_ENSURABLE_BYTESTRING_EXTRA: Dict[BuiltInFun, Tuple[Tuple[int, Check], ...]] = {
    # constrDataD :: Word64 -> [Data] -> Data (Builtins.hs:1763-1770)
    _F.ConstrData: ((0, _word64),),
    # scalarMulE (Builtins.hs:1919-1927, 1992-2000)
    _F.Bls12_381_G1_ScalarMul: ((0, _bls_scalar),),
    _F.Bls12_381_G2_ScalarMul: ((0, _bls_scalar),),
    # writeBitsD: input longer than maximumInputLength fails (Builtins.hs:2217-2235)
    _F.WriteBits: ((0, _write_bits_input),),
    # shiftByteStringD / rotateByteStringD :: BS.ByteString -> Int -> ... (Builtins.hs:2255-2284)
    _F.ShiftByteString: ((1, _int),),
    _F.RotateByteString: ((1, _int),),
}


#: Arguments that are ``Word8`` in every variant.
_WORD8_ARGS_ALL: Dict[BuiltInFun, Tuple[int, ...]] = {
    # replicateByteD :: NumBytesCostedAsNumWords -> Word8 -> ... (Builtins.hs:2248-2251)
    _F.ReplicateByte: (1,),
}


def _checks(
    builtin: BuiltInFun, semvar: BuiltinSemanticsVariant
) -> Tuple[Tuple[int, Check], ...]:
    out: List[Tuple[int, Check]] = [(i, _int) for i in _INT_ARGS_ALL.get(builtin, ())]
    out += [(i, _word8) for i in _WORD8_ARGS_ALL.get(builtin, ())]
    if ensurable_integer(semvar):
        out += [(i, _cinteger) for i in _CINTEGER_ARGS.get(builtin, ())]
        if builtin == _F.ConsByteString:
            # consByteStringMeaning_V1 with ensurableInteger: CInteger -> CByteString
            # (Builtins.hs:1270-1276). Variant E uses _V2 (Word8), checked below.
            if consbytestring_reduces_modulo_256(semvar):
                out.append((0, _cinteger))
    if ensurable_byte_string(semvar):
        out += [(i, _cbytestring) for i in _CBYTESTRING_ARGS.get(builtin, ())]
        out += list(_ENSURABLE_BYTESTRING_EXTRA.get(builtin, ()))
    if builtin == _F.ConsByteString and not consbytestring_reduces_modulo_256(semvar):
        # consByteStringMeaning_V2 :: Word8 -> ... (Builtins.hs:1296-1312)
        out.append((0, _word8))
    return tuple(sorted(out, key=lambda c: c[0]))


_CHECK_CACHE: Dict[Tuple[BuiltInFun, BuiltinSemanticsVariant], tuple] = {}


def check_unlifting(
    builtin: BuiltInFun, arguments: List[AST], semvar: BuiltinSemanticsVariant
) -> None:
    """Raise :class:`UnliftingError` if an argument fails the variant's unlifting checks.

    Arguments are checked in order, as Haskell unlifts them. Arguments of the
    wrong constant type are left to the denotation, which fails on them.
    """
    key = (builtin, semvar)
    checks = _CHECK_CACHE.get(key)
    if checks is None:
        checks = _CHECK_CACHE[key] = _checks(builtin, semvar)
    for i, check in checks:
        if i < len(arguments):
            check(arguments[i])


# --- Argument measures ---------------------------------------------------------------


def _text_costed_by_byte_length(c: AST) -> int:
    """``TextCostedByByteLength``: UTF-8 length in bytes, ``quot`` 4 (ExMemoryUsage.hs:337-342)."""
    if isinstance(c, BuiltinString):
        return len(c.value.encode("utf-8", "surrogatepass")) // 4
    return c.ex_mem()


def _integer_costed_literally(c: AST) -> int:
    """``IntegerCostedLiterally``: ``abs n``, narrowed to ``maxBound :: SatInt`` (ExMemoryUsage.hs:305-314)."""
    if isinstance(c, BuiltinInteger):
        return min(abs(c.value), INT64_MAX)
    return c.ex_mem()


def _one(c: AST) -> int:
    """``ExMemoryUsage`` of ``Int``, ``Word8`` and ``Word64``: always 1 (ExMemoryUsage.hs:264-270, 344-346)."""
    return 1


def variant_measures(
    builtin: BuiltInFun, semvar: BuiltinSemanticsVariant
) -> Optional[Tuple[Optional[Callable[[AST], int]], ...]]:
    """Per-argument measures that depend on the variant, or ``None`` if none do."""
    if builtin in (_F.AppendString, _F.EqualsString):
        if strings_costed_by_byte_length(semvar):
            return (_text_costed_by_byte_length, _text_costed_by_byte_length)
        return None
    if builtin == _F.EncodeUtf8:
        if strings_costed_by_byte_length(semvar):
            return (_text_costed_by_byte_length,)
        return None
    if builtin in (_F.ShiftByteString, _F.RotateByteString):
        # D-G: Int (measure 1); A-C: IntegerCostedLiterally (Builtins.hs:2255-2284).
        if ensurable_byte_string(semvar):
            return (None, _one)
        return (None, _integer_costed_literally)
    if builtin == _F.ConsByteString:
        # _V2 takes a Word8 (measure 1); _V1 an Integer/CInteger (Builtins.hs:1261-1320).
        if not consbytestring_reduces_modulo_256(semvar):
            return (_one, None)
        return None
    if builtin == _F.ConstrData and ensurable_byte_string(semvar):
        return (_one, None)
    if builtin in (_F.SliceByteString,):
        return (_one, _one, None)
    if builtin in (_F.IndexByteString, _F.ReadBit):
        return (None, _one)
    return None


# --- Denotations ---------------------------------------------------------------------


def _cons_bytestring_v1(x: AST, xs: AST):
    """``consByteStringMeaning_V1``: ``BS.cons (fromIntegral x)``, the byte is ``x mod 256``."""
    if not isinstance(x, BuiltinInteger) or not isinstance(xs, BuiltinByteString):
        raise UnliftingError("consByteString: wrong argument types")
    return BuiltinByteString(bytes([x.value % 256]) + xs.value)


def variant_denotation(builtin: BuiltInFun, semvar: BuiltinSemanticsVariant):
    """A denotation that replaces the shared one in this variant, or ``None``."""
    if builtin == _F.ConsByteString and consbytestring_reduces_modulo_256(semvar):
        return _cons_bytestring_v1
    return None
