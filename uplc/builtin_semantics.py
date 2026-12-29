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

import functools

from typing import Callable, Dict, List, Optional, Tuple

from .ast import (
    AST,
    BuiltInFun,
    BuiltinBLS12381G1Element,
    BuiltinBLS12381G2Element,
    BuiltinBool,
    BuiltinByteString,
    BuiltinInteger,
    BuiltinArray,
    BuiltinList,
    BuiltinPair,
    BuiltinString,
    BuiltinTypeError,
    BuiltinValue,
    Constant,
    PlutusData,
    show_int,
)
from . import ex_memory_usage as _exmem
from .universe import constant_uni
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
    "SOME_CONSTANT",
    "ListOf",
    "PairOf",
    "check_after_costing",
    "unlift_arguments",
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
        raise UnliftingError(f"{show_int(arg.value)} is not within the bounds of Int")


def _word64(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (0 <= arg.value <= WORD64_MAX):
        raise UnliftingError(
            f"{show_int(arg.value)} is not within the bounds of Word64"
        )


def _word8(arg: AST) -> None:
    if isinstance(arg, BuiltinInteger) and not (0 <= arg.value <= 255):
        raise UnliftingError(f"{show_int(arg.value)} is not within the bounds of Word8")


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
    # indexArray :: SomeConstant uni (Vector a) -> Int -> ... (Builtins.hs:2414)
    _F.IndexArray: (1,),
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

#: Other unlifting checks in variants D to G.
_ENSURABLE_BYTESTRING_EXTRA: Dict[BuiltInFun, Tuple[Tuple[int, Check], ...]] = {
    # constrDataD :: Word64 -> [Data] -> Data (Builtins.hs:1763-1770)
    _F.ConstrData: ((0, _word64),),
    # shiftByteStringD / rotateByteStringD :: BS.ByteString -> Int -> ... (Builtins.hs:2255-2284)
    _F.ShiftByteString: ((1, _int),),
    _F.RotateByteString: ((1, _int),),
}

#: Bounds a denotation checks in variants D to G: they fail in ``BuiltinResult``,
#: after the application is costed.
_ENSURABLE_BYTESTRING_AFTER_COSTING: Dict[BuiltInFun, Tuple[Tuple[int, Check], ...]] = {
    # scalarMulE :: Integer -> Element -> BuiltinResult Element
    # (Builtins.hs:1919-1927, 1992-2000; Crypto/BLS12_381/G1.hs:124-127, G2.hs likewise)
    _F.Bls12_381_G1_ScalarMul: ((0, _bls_scalar),),
    _F.Bls12_381_G2_ScalarMul: ((0, _bls_scalar),),
    # writeBitsD: input longer than maximumInputLength fails (Builtins.hs:2217-2235)
    _F.WriteBits: ((0, _write_bits_input),),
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


# --- Unlifting: the Haskell argument types -------------------------------------------


class ListOf:
    """A ``[a]`` argument of a concrete element type: unlifts only a list of ``a``."""

    __slots__ = ("elem",)

    def __init__(self, elem):
        self.elem = elem


class PairOf:
    """A ``(a, b)`` element type of a concrete list argument."""

    __slots__ = ("fst", "snd")

    def __init__(self, fst, snd):
        self.fst = fst
        self.snd = snd


#: A ``SomeConstant uni a`` argument: any constant unlifts (``readKnownConstant``);
#: the denotation pattern-matches on the constant's type, after costing.
SOME_CONSTANT = object()

#: The argument types of the builtins whose Haskell type is not the one their
#: denotation's ``typechecked`` names: polymorphic ``SomeConstant`` arguments
#: and lists of a concrete element type (Builtins.hs). The others unlift to
#: their ``typechecked`` class (``AST`` is ``Opaque val``: any value).
_UNLIFT_TYPES = {
    # chooseListDenotation :: SomeConstant uni [a] -> b -> b -> ... (Builtins.hs:1682)
    _F.ChooseList: (SOME_CONSTANT, AST, AST),
    # fstPair / sndPair :: SomeConstant uni (a, b) -> ... (Builtins.hs:1657, 1669)
    _F.FstPair: (SOME_CONSTANT,),
    _F.SndPair: (SOME_CONSTANT,),
    # mkCons :: SomeConstant uni a -> SomeConstant uni [a] -> ... (Builtins.hs:1697)
    _F.MkCons: (SOME_CONSTANT, SOME_CONSTANT),
    # headList / tailList / nullList :: SomeConstant uni [a] -> ... (Builtins.hs:1715-1745)
    _F.HeadList: (SOME_CONSTANT,),
    _F.TailList: (SOME_CONSTANT,),
    _F.NullList: (SOME_CONSTANT,),
    # dropList :: IntegerCostedLiterally -> SomeConstant uni [a] -> ... (Builtins.hs:2348)
    _F.DropList: (BuiltinInteger, SOME_CONSTANT),
    # lengthOfArray / listToArray (Builtins.hs:2397, 2405)
    _F.LengthOfArray: (SOME_CONSTANT,),
    _F.ListToArray: (SOME_CONSTANT,),
    # indexArray :: SomeConstant uni (Vector a) -> Int -> ... (Builtins.hs:2414)
    _F.IndexArray: (SOME_CONSTANT, BuiltinInteger),
    # multiIndexArray :: SomeConstant uni (Vector a) -> [Integer] -> ... (Builtins.hs:2506)
    _F.MultiIndexArray: (SOME_CONSTANT, ListOf(BuiltinInteger)),
    # constrData :: Word64/Integer -> [Data] -> Data (Builtins.hs:1765, 1772)
    _F.ConstrData: (BuiltinInteger, ListOf(PlutusData)),
    # mapData :: [(Data, Data)] -> Data; listData :: [Data] -> Data (Builtins.hs:1779, 1786)
    _F.MapData: (ListOf(PairOf(PlutusData, PlutusData)),),
    _F.ListData: (ListOf(PlutusData),),
    # writeBitsD :: BS.ByteString -> [Integer] -> Bool -> ... (Builtins.hs:2219-2246)
    _F.WriteBits: (BuiltinByteString, ListOf(BuiltinInteger), BuiltinBool),
    # multiScalarMul :: [Integer] -> [Element] -> ... (Builtins.hs:2430, 2438)
    _F.Bls12_381_G1_MultiScalarMul: (
        ListOf(BuiltinInteger),
        ListOf(BuiltinBLS12381G1Element),
    ),
    _F.Bls12_381_G2_MultiScalarMul: (
        ListOf(BuiltinInteger),
        ListOf(BuiltinBLS12381G2Element),
    ),
    # keepPolicies / dropPolicies :: [ByteString] -> ValueOuterDepth -> ... (Builtins.hs:2532, 2539)
    _F.KeepPolicies: (ListOf(BuiltinByteString), BuiltinValue),
    _F.DropPolicies: (ListOf(BuiltinByteString), BuiltinValue),
}


def _element_unlifts(sample: AST, typ) -> bool:
    if isinstance(typ, PairOf):
        return (
            isinstance(sample, BuiltinPair)
            and _element_unlifts(sample.l_value, typ.fst)
            and _element_unlifts(sample.r_value, typ.snd)
        )
    if isinstance(typ, ListOf):
        return isinstance(sample, BuiltinList) and _element_unlifts(
            sample.sample_value, typ.elem
        )
    return isinstance(sample, typ)


#: ``notAConstant = structuralUnliftingError "Not a constant"`` (Builtin/Result.hs:142).
NOT_A_CONSTANT = "Not a constant"


def _expected_uni(typ):
    """The ``DefaultUni`` type an unlifting type stands for."""
    from . import universe as _u

    if isinstance(typ, ListOf):
        return _u.uni_list(_expected_uni(typ.elem))
    if isinstance(typ, PairOf):
        return _u.uni_pair(_expected_uni(typ.fst), _expected_uni(typ.snd))
    if issubclass(typ, PlutusData):
        return _u.DefaultUni.Data
    return _atom_of_class()[typ]


def _type_mismatch(typ, a: AST) -> str:
    """The structural unlifting error of an argument that does not unlift to ``typ``.

    A non-constant is ``notAConstant`` (``asConstant``, Builtin/HasConstant.hs:61);
    a constant of another type is ``typeMismatchError uniExp uniAct``
    (Builtin/KnownType.hs:284-295): ``Type mismatch: expected: <t>; actual: <t>``.
    """
    from . import universe as _u

    if not isinstance(a, Constant):
        return NOT_A_CONSTANT
    return (
        "Type mismatch: expected: "
        + _u.display_uni(_expected_uni(typ))
        + "; actual: "
        + _u.display_uni(_u.constant_uni(a))
    )


@functools.lru_cache(maxsize=None)
def _atom_of_class() -> dict:
    """uplc's constant class of each atomic built-in type."""
    from . import universe as _u
    from . import ast as _ast

    U = _u.DefaultUni
    return {
        BuiltinInteger: U.Integer,
        BuiltinByteString: U.ByteString,
        BuiltinString: U.String,
        _ast.BuiltinUnit: U.Unit,
        BuiltinBool: U.Bool,
        BuiltinBLS12381G1Element: U.BLS12_381_G1_Element,
        BuiltinBLS12381G2Element: U.BLS12_381_G2_Element,
        _ast.BuiltinBLS12381Mlresult: U.BLS12_381_MlResult,
        BuiltinValue: U.Value,
    }


#: (builtin, variant, denotation) -> per argument: (type, operational checks).
_UNLIFT_CACHE: Dict[tuple, tuple] = {}


def _unlifting_of(builtin: BuiltInFun, eval_fun, semvar: BuiltinSemanticsVariant):
    types = _UNLIFT_TYPES.get(builtin)
    if types is None:
        types = getattr(eval_fun, "arg_types", None)
    if types is None:
        types = (AST,) * eval_fun.__code__.co_argcount
    checks = _checks(builtin, semvar)
    return tuple(
        (typ, tuple(c for j, c in checks if j == i)) for i, typ in enumerate(types)
    )


def unlift_arguments(
    builtin: BuiltInFun,
    eval_fun,
    arguments: List[AST],
    semvar: BuiltinSemanticsVariant,
) -> bool:
    """Unlift a saturated builtin application's arguments, before it is costed.

    Haskell's deferred unlifting runs the ``readKnown`` of every argument left
    to right when the builtin is saturated and stops at the first failure
    (``toMonoF``, a ``ReadKnownM`` chain, PlutusCore/Builtin/Meaning.hs:231-260).
    Per argument the type is unlifted first (a mismatch, or a non-constant
    where a constant is expected, is a structural error: :class:`uplc.ast.BuiltinTypeError`),
    then the bounds of its Haskell type (``Int``, ``Word8``, ``Word64``,
    ``CInteger``, ``CByteString``: an operational :class:`UnliftingError`).

    Returns whether a ``Data`` argument has a constructor other than the one
    the denotation expects (``unIData`` and friends): that fails in the
    denotation, after costing (Builtins.hs:1806-1860).
    """
    return unlift_with_spec(unlifting_spec(builtin, eval_fun, semvar), arguments)


def unlifting_spec(
    builtin: BuiltInFun, eval_fun, semvar: BuiltinSemanticsVariant
) -> tuple:
    """Per argument of ``builtin``: its unlifting type and its operational checks.

    The machine looks this up once per builtin and evaluation
    (:meth:`uplc.machine.Machine.eval`) and unlifts with
    :func:`unlift_with_spec`, which is :func:`unlift_arguments` itself.
    """
    key = (builtin, semvar, eval_fun)
    spec = _UNLIFT_CACHE.get(key)
    if spec is None:
        spec = _UNLIFT_CACHE[key] = _unlifting_of(builtin, eval_fun, semvar)
    return spec


def unlift_with_spec(spec: tuple, arguments: List[AST]) -> bool:
    """:func:`unlift_arguments` with the builtin's :func:`unlifting_spec` given."""
    wrong_data_constructor = False
    for i, (a, (typ, checks)) in enumerate(zip(arguments, spec)):
        if typ is AST:
            pass
        elif typ is SOME_CONSTANT:
            if not isinstance(a, Constant):
                raise BuiltinTypeError(NOT_A_CONSTANT)
        elif isinstance(typ, ListOf):
            if not (
                isinstance(a, BuiltinList)
                and _element_unlifts(a.sample_value, typ.elem)
            ):
                raise BuiltinTypeError(_type_mismatch(typ, a))
        elif not isinstance(a, typ):
            if isinstance(a, PlutusData) and issubclass(typ, PlutusData):
                wrong_data_constructor = True
            else:
                raise BuiltinTypeError(_type_mismatch(typ, a))
        for check in checks:
            check(a)
    return wrong_data_constructor


_EXPECTED_LIST = "Expected a list but got something else"
_EXPECTED_PAIR = "Expected a pair but got something else"
_EXPECTED_ARRAY = "Expected an array but got something else"

#: builtin -> (argument, class, text): the shape a ``SomeConstant`` argument
#: must have, else ``structuralUnliftingError text`` (Builtins.hs:1655-1745,
#: 2345-2420, 2500-2515).
_SOME_CONSTANT_SHAPES = {
    _F.FstPair: (0, BuiltinPair, _EXPECTED_PAIR),
    _F.SndPair: (0, BuiltinPair, _EXPECTED_PAIR),
    _F.ChooseList: (0, BuiltinList, _EXPECTED_LIST),
    _F.MkCons: (1, BuiltinList, _EXPECTED_LIST),
    _F.HeadList: (0, BuiltinList, _EXPECTED_LIST),
    _F.TailList: (0, BuiltinList, _EXPECTED_LIST),
    _F.NullList: (0, BuiltinList, _EXPECTED_LIST),
    _F.DropList: (1, BuiltinList, _EXPECTED_LIST),
    _F.ListToArray: (0, BuiltinList, _EXPECTED_LIST),
    _F.LengthOfArray: (0, BuiltinArray, _EXPECTED_ARRAY),
    _F.IndexArray: (0, BuiltinArray, _EXPECTED_ARRAY),
    _F.MultiIndexArray: (0, BuiltinArray, _EXPECTED_ARRAY),
}


def checks_after_costing(builtin: BuiltInFun, semvar: BuiltinSemanticsVariant) -> bool:
    """Whether :func:`check_after_costing` checks anything for ``builtin`` in ``semvar``.

    When it does not, the machine skips the call (it would return at once).
    """
    return builtin in _SOME_CONSTANT_SHAPES or (
        ensurable_byte_string(semvar) and builtin in _ENSURABLE_BYTESTRING_AFTER_COSTING
    )


def check_after_costing(
    builtin: BuiltInFun, arguments: List[AST], semvar: BuiltinSemanticsVariant
) -> None:
    """The checks a denotation makes before it computes (``BuiltinResult``), after costing.

    The polymorphic builtins take a ``SomeConstant`` and fail structurally on
    a constant of the wrong shape, with the denotation's own text.
    """
    shape = _SOME_CONSTANT_SHAPES.get(builtin)
    if shape is not None:
        i, cls, text = shape
        if not isinstance(arguments[i], cls):
            raise BuiltinTypeError(text)
        if builtin is _F.MkCons:
            x, xs = arguments
            if constant_uni(x) != constant_uni(xs.sample_value):
                raise BuiltinTypeError(
                    "The type of the value does not match the type of elements in the list"
                )
    if ensurable_byte_string(semvar):
        for i, check in _ENSURABLE_BYTESTRING_AFTER_COSTING.get(builtin, ()):
            check(arguments[i])


# --- Argument measures ---------------------------------------------------------------
#
# Each measure returns a ``CostStream`` (uplc.ex_memory_usage).

_text_costed_by_byte_length = _exmem.text_costed_by_byte_length
_integer_costed_literally = _exmem.integer_costed_literally
_one = _exmem.one


def variant_measures(
    builtin: BuiltInFun, semvar: BuiltinSemanticsVariant
) -> Optional[Tuple[Optional[Callable[[AST], List[int]]], ...]]:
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
