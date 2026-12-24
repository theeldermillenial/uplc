"""Flat decoding of Untyped Plutus Core programs: strict, iterative, Haskell-exact.

Ported from SteelSwap/vibe-node (#183,
packages/vibe-cardano/src/vibe/cardano/plutus/core/flat.py@0bd9fdc);
released under the MIT licence by the copyright holder for inclusion in uplc.
The port builds uplc's own AST (:mod:`uplc.ast`) directly, so uplc has one flat
decoder.

Haskell (plutus-core 1.71.0.0):

* ``UntypedPlutusCore.Core.Instance.Flat``: ``termTagWidth``, ``decodeTerm``
  with its three check hooks, ``decodeProgram``, ``UnrestrictedProgram``.
* ``PlutusCore.FlatInstances``: ``constantWidth``, ``decodeKindedUniFlat``,
  ``Flat Version``, ``Flat Data`` via ``FlatViaSerialise``, de Bruijn
  ``Index`` as ``Word64``, ``Binder DeBruijn`` encodes nothing.
* ``PlutusCore.Default.Universe.decodeDefaultUniValue``: constant values; lists
  and arrays are both flat lists.
* ``PlutusCore.Default.Builtins``: ``instance Flat DefaultFun``.
* ``PlutusCore.Value``: ``Flat K``, ``Flat Quantity``, ``Flat Value`` and
  ``buildValueWith``.
* ``PlutusCore.Crypto.BLS12_381.{G1,G2,Pairing}``: decoding a BLS12-381
  constant always fails.
* The ``flat`` library port in ``flat/src/PlutusCore/Flat/``: ``Run.unflatWith``,
  ``Filler.postAlignedDecoder``, ``Decoder.Run.strictDecoder`` (the input must
  end exactly after the final filler), ``Decoder.Prim`` and ``Decoder.Strict``.

What :func:`decode_program` accepts and rejects is exactly what ``unflatWith
(decodeProgram decodeDefaultUniValue checkConstant checkBuiltin checkConstr)``
accepts and rejects, which is what the ledger's ``deserialiseScript`` runs. In
particular:

* no trailing bits or bytes: after the term comes a filler (``0*1``) that must
  end exactly at the end of the input;
* fillers may be non-canonical (several zero bytes), as may variable-length
  integers (``0x80 0x00`` is 0) and byte-string chunking, all as in Haskell;
* a de Bruijn index or ``constr`` tag above 2^64-1 is rejected (``dWord64``);
* ``constr``/``case`` are rejected in programs of version < 1.1.0;
* the decoder never recurses on input depth, so a 200k-deep term decodes.

Every decode failure is a :class:`FlatDecodeError`. Any other exception is a
bug: it propagates loudly and must never be read as "the script is malformed".
"""

from __future__ import annotations

from typing import Callable, Optional

from . import data_codec
from .ast import (
    Apply,
    BuiltIn,
    BuiltInFun,
    BuiltinArray,
    BuiltinBool,
    BuiltinByteString,
    BuiltinInteger,
    BuiltinList,
    BuiltinPair,
    BuiltinString,
    BuiltinUnit,
    BuiltinValue,
    Case,
    Constant,
    Constr,
    Delay,
    Error,
    Force,
    Lambda,
    Program,
    Variable,
)
from .transformer.undebrujin_variables import OutOfBoundsIndex
from .universe import (
    CONSTANT_TAG_WIDTH,
    DefaultUni,
    Uni,
    UniApply,
    decode_kinded_uni,
    sample_constant,
)
from .value import ValueBuildError, build_value_with, is_key, is_quantity

__all__ = [
    "BUILTIN_TAG_WIDTH",
    "CheckBuiltin",
    "CheckConstant",
    "CheckConstr",
    "FlatDecodeError",
    "FreeVariableError",
    "TERM_TAG_WIDTH",
    "UplcDeserializer",
    "decode_program",
]

#: ``termTagWidth = 4``.
TERM_TAG_WIDTH = 4
#: ``builtinTagWidth = 7``: builtin tags are 7 bits.
BUILTIN_TAG_WIDTH = 7

#: Plutus Core 1.1.0 introduces ``constr`` and ``case``.
PLC_VERSION_110 = (1, 1, 0)

_FUN_BY_TAG = {f.value: f for f in BuiltInFun}
_MAX_BUILTIN_TAG = max(_FUN_BY_TAG)

#: ``SomeTypeIn uni -> Maybe String``: reject a constant's type with a message, or ``None``.
CheckConstant = Callable[[Uni], Optional[str]]
#: ``fun -> Maybe String``: reject a builtin with a message, or ``None``.
CheckBuiltin = Callable[[BuiltInFun], Optional[str]]
#: ``Int -> Maybe String``: reject a ``constr`` by its **number of fields**, or ``None``.
CheckConstr = Callable[[int], Optional[str]]


class FlatDecodeError(ValueError):
    """The flat decoder failed: Haskell's ``DecodeException`` or a ``fail`` in a ``Get``.

    ``Left`` from ``unflatWith``; in ``deserialiseScript`` it becomes a
    ``CBORDeserialiseError`` (a phase-1 failure).
    """


class FreeVariableError(FlatDecodeError, OutOfBoundsIndex):
    """A de Bruijn index that no enclosing lambda binds (index 0 or too large).

    Raised only when decoding to named variables (``unDeBruijnProgram``, as
    the conformance runner's ``decodeFlatProg`` does). The on-chain decoder
    itself keeps de Bruijn indices and lets the machine fail on them.
    """


# --- the bit reader (PlutusCore.Flat.Decoder.Prim / .Strict) -------------------------


class _Reader:
    """A big-endian bit cursor over a byte string (``S { currPtr, usedBits }``)."""

    __slots__ = ("buf", "end", "pos", "used")

    def __init__(self, buf: bytes) -> None:
        self.buf = buf
        self.end = len(buf)
        self.pos = 0
        self.used = 0

    def bits(self, n: int) -> int:
        """``dBEBits8 n`` (1 <= n <= 8): the next ``n`` bits, right-aligned."""
        if (self.end - self.pos) * 8 - self.used < n:
            raise FlatDecodeError("Not enough space")  # ensureBits / notEnoughSpace
        pos, used = self.pos, self.used
        if used + n <= 8:
            v = (self.buf[pos] >> (8 - used - n)) & ((1 << n) - 1)
        else:
            w = (self.buf[pos] << 8) | self.buf[pos + 1]
            v = (w >> (16 - used - n)) & ((1 << n) - 1)
        used += n
        if used >= 8:
            self.pos = pos + 1
            self.used = used - 8
        else:
            self.used = used
        return v

    def bit(self) -> bool:
        """``dBool``: one bit."""
        if self.pos >= self.end:
            raise FlatDecodeError("Not enough space")
        b = (self.buf[self.pos] >> (7 - self.used)) & 1
        if self.used == 7:
            self.pos += 1
            self.used = 0
        else:
            self.used += 1
        return b == 1

    def filler(self) -> None:
        """``dFiller`` / ``Flat Filler``: zero bits up to and including a one bit."""
        while not self.bit():
            pass

    def word64(self) -> int:
        """``dWord64``: at most 10 groups of 7 bits, value < 2^64.

        ``wordStep`` for shifts 0..56, then ``lastStep 63``, which fails on a
        continuation bit or on a final group above 1 (``countLeadingZeros w < 63``).
        """
        v = 0
        for shl in range(0, 63, 7):
            tw = self.bits(8)
            v |= (tw & 0x7F) << shl
            if tw < 0x80:
                return v
        tw = self.bits(8)
        if tw > 1:
            # ``wordErr v``: ``"Unexpected extra byte in unsigned integer" ++ show
            # v`` (no separator), with ``v = n .|. w `shift` 63`` in ``Word64``,
            # so only the low bit of ``w = tw .&. 127`` survives the shift.
            shown = v | ((tw & 1) << 63)
            raise FlatDecodeError(f"Unexpected extra byte in unsigned integer{shown}")
        return v | (tw << 63)

    def natural(self) -> int:
        """``dNatural`` / ``dUnsigned``: unbounded groups of 7 bits, low group first."""
        v = 0
        shl = 0
        while True:
            tw = self.bits(8)
            v |= (tw & 0x7F) << shl
            if tw < 0x80:
                return v
            shl += 7

    def integer(self) -> int:
        """``dInteger = zagZig <$> dNatural``."""
        n = self.natural()
        return (n >> 1) ^ -(n & 1)

    def bytestring(self) -> bytes:
        """``dByteString = dFiller >> dByteString_``: pre-aligned length-prefixed chunks.

        After the filler the cursor must be byte aligned (``getChunksInfo``
        fails with ``usedBits /= 0`` otherwise). Chunks of any length
        1..255 are accepted; a zero length ends the string.
        """
        self.filler()
        if self.used != 0:
            raise FlatDecodeError("usedBits /= 0")
        buf = self.buf
        end = self.end
        pos = self.pos
        parts: list[bytes] = []
        while True:
            if pos >= end:
                raise FlatDecodeError("Not enough space")
            n = buf[pos]
            pos += 1
            if n == 0:
                break
            if end - pos < n:
                raise FlatDecodeError("Not enough space")
            parts.append(buf[pos : pos + n])
            pos += n
        self.pos = pos
        return b"".join(parts)

    def text(self) -> str:
        """``dUTF8``: a byte string that must be valid UTF-8 (``decodeUtf8'``)."""
        bs = self.bytestring()
        try:
            return bs.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise FlatDecodeError(f"Input contains invalid UTF-8 data{exc}") from None


# --- decoding --------------------------------------------------------------------------


def decode_program(
    data: bytes,
    *,
    check_constant: Optional[CheckConstant] = None,
    check_builtin: Optional[CheckBuiltin] = None,
    check_constr: Optional[CheckConstr] = None,
    named: bool = True,
    allow_free: bool = False,
    allow_trailing: bool = False,
) -> Program:
    """Decode a whole flat-encoded program (the bytes inside the CBOR wrapper).

    Haskell: ``unflatWith (decodeProgram decodeDefaultUniValue checkConstant
    checkBuiltin checkConstr)``. With no hooks this is the
    ``UnrestrictedProgram`` decoder, which the conformance suite and
    ``uplc --if flat`` use; ``deserialiseScript`` passes hooks that bound
    constant types, builtins and ``constr`` arity by ledger language and
    protocol version (see :func:`uplc.tools.unflatten`).

    ``named=True`` (the default) gives variables unique names ``v0, v1, ...``
    in binding order, as :class:`~uplc.transformer.undebrujin_variables.
    UnDeBrujinVariableTransformer` does, and raises :class:`FreeVariableError`
    for an unbound index, unless ``allow_free`` is set: then an unbound
    index ``i`` becomes ``Variable("free_i")``, which no lambda binds, so
    evaluating it fails in the machine as it does in Haskell (the on-chain
    decoder keeps de Bruijn indices and does not check them).
    ``named=False`` keeps de Bruijn indices (``Variable("1")`` is the
    innermost binder, lambdas are named ``_``).

    ``allow_trailing=True`` stops after the program's filler and ignores the
    rest of the input; Haskell's ``strictDecoder`` never does that.

    Raises :class:`FlatDecodeError`.
    """
    r = _Reader(bytes(data))
    version = (r.natural(), r.natural(), r.natural())
    term = _decode_term(
        r, version, check_constant, check_builtin, check_constr, named, allow_free
    )
    r.filler()  # postAlignedDecoder: the closing Filler
    if not allow_trailing and (r.pos != r.end or r.used != 0):
        raise FlatDecodeError("Too much space")  # strictDecoder: tooMuchSpace
    return Program(version, term)


# Continuation frames for the term decoder.
_F_LAM = 0
_F_DELAY = 1
_F_FORCE = 2
_F_APP_FUN = 3
_F_APP_ARG = 4
_F_CONSTR = 5
_F_CASE_SCRUT = 6
_F_CASE_BRANCHES = 7

_DELAY_FRAME = (_F_DELAY,)
_FORCE_FRAME = (_F_FORCE,)
_APP_FUN_FRAME = (_F_APP_FUN,)
_CASE_SCRUT_FRAME = (_F_CASE_SCRUT,)


def _decode_term(
    r: _Reader,
    version: tuple,
    check_constant: Optional[CheckConstant],
    check_builtin: Optional[CheckBuiltin],
    check_constr: Optional[CheckConstr],
    named: bool,
    allow_free: bool = False,
):
    """``decodeTerm`` with an explicit continuation stack.

    The bits are read in exactly the order Haskell's ``go`` reads them; the
    stack only replaces Haskell's (unbounded) call stack. With ``named``, the
    binder names in scope are tracked alongside, so un-de-Bruijn happens in
    the same pass (and therefore also without recursion).
    """
    stack: list[tuple] = []
    scope: list[str] = []
    lam_count = 0
    while True:
        tag = r.bits(TERM_TAG_WIDTH)
        if tag == 3:
            stack.append(_APP_FUN_FRAME)
            continue
        if tag == 2:  # LamAbs: the Binder DeBruijn decodes no bits
            if named:
                name = f"v{lam_count}"
                lam_count += 1
                scope.append(name)
            else:
                name = "_"
            stack.append((_F_LAM, name))
            continue
        if tag == 1:
            stack.append(_DELAY_FRAME)
            continue
        if tag == 5:
            stack.append(_FORCE_FRAME)
            continue
        if tag == 0:
            index = r.word64()
            if named:
                if index == 0 or index > len(scope):
                    if not allow_free:
                        raise FreeVariableError(f"Variable index {index} is free")
                    result = Variable(f"free_{index}")
                else:
                    result = Variable(scope[-index])
            else:
                result = Variable(str(index))
        elif tag == 4:
            result = _decode_constant(r, check_constant)
        elif tag == 7:
            ftag = r.bits(BUILTIN_TAG_WIDTH)
            if ftag > _MAX_BUILTIN_TAG:
                raise FlatDecodeError(f"Failed to decode builtin tag, got: {ftag}")
            fun = _FUN_BY_TAG[ftag]
            if check_builtin is not None:
                msg = check_builtin(fun)
                if msg is not None:
                    raise FlatDecodeError(msg)
            result = BuiltIn(fun)
        elif tag == 6:
            result = Error()
        elif tag == 8:
            if version < PLC_VERSION_110:
                raise FlatDecodeError(
                    "'constr' is not allowed before version 1.1.0, "
                    f"this program has version: {_show_version(version)}"
                )
            ctag = r.word64()
            if r.bit():
                stack.append((_F_CONSTR, ctag, []))
                continue
            result = _finish_constr(ctag, [], check_constr)
        elif tag == 9:
            if version < PLC_VERSION_110:
                raise FlatDecodeError(
                    "'case' is not allowed before version 1.1.0, "
                    f"this program has version: {_show_version(version)}"
                )
            stack.append(_CASE_SCRUT_FRAME)
            continue
        else:
            raise FlatDecodeError(f"Unknown term constructor tag: {tag}")

        # A term is complete: hand it to the innermost waiting frame.
        while stack:
            frame = stack[-1]
            kind = frame[0]
            if kind == _F_APP_FUN:
                stack[-1] = (_F_APP_ARG, result)
                break
            if kind == _F_APP_ARG:
                stack.pop()
                result = Apply(frame[1], result)
            elif kind == _F_LAM:
                stack.pop()
                if named:
                    scope.pop()
                result = Lambda(frame[1], result)
            elif kind == _F_DELAY:
                stack.pop()
                result = Delay(result)
            elif kind == _F_FORCE:
                stack.pop()
                result = Force(result)
            elif kind == _F_CONSTR:
                frame[2].append(result)
                if r.bit():
                    break
                stack.pop()
                result = _finish_constr(frame[1], frame[2], check_constr)
            elif kind == _F_CASE_SCRUT:
                if r.bit():
                    stack[-1] = (_F_CASE_BRANCHES, result, [])
                    break
                stack.pop()
                result = Case(result, [])
            else:  # _F_CASE_BRANCHES
                frame[2].append(result)
                if r.bit():
                    break
                stack.pop()
                result = Case(frame[1], frame[2])
        else:
            return result


def _show_version(version: tuple) -> str:
    return ".".join(str(v) for v in version)


def _finish_constr(tag: int, fields: list, check_constr: Optional[CheckConstr]):
    """``Constr`` once its field list is decoded; ``constrPred`` sees the field count."""
    if check_constr is not None:
        msg = check_constr(len(fields))
        if msg is not None:
            raise FlatDecodeError(msg)
    return Constr(tag, fields)


def _decode_constant(r: _Reader, check_constant: Optional[CheckConstant]) -> Constant:
    """``handleTerm 4``: type tags, ``checkStar``, hook, value."""
    tags: list[int] = []
    while r.bit():  # decodeListWith decodeConstant
        tags.append(r.bits(CONSTANT_TAG_WIDTH))
    decoded = decode_kinded_uni(tags)
    if decoded is None:
        raise FlatDecodeError("Failed to decode a universe")
    uni, arity = decoded
    if arity != 0:
        raise FlatDecodeError("A non-star type can't have a value to decode")
    if check_constant is not None:
        msg = check_constant(uni)
        if msg is not None:
            raise FlatDecodeError(msg)
    return _decode_value(r, uni)


def _decode_value(r: _Reader, uni: Uni) -> Constant:
    """``decodeDefaultUniValue uni``, iterative over nested types.

    Lists and arrays are flat lists (``decodeListWith``; one cons bit per
    element, even for ``unit`` elements that take no bits); pairs are the
    first value then the second.
    """
    # Frames: [0, list_uni, items] for a list or array being read,
    #         [1, second_uni] while the first component of a pair is read,
    #         [2, first_value] while the second component is read.
    stack: list[list] = []
    cur = uni
    while True:
        if isinstance(cur, UniApply):
            fun = cur.fun
            if isinstance(fun, UniApply):  # (pair a b)
                stack.append([1, cur.arg])
                cur = fun.arg
                continue
            # (list a) or (array a)
            if r.bit():
                stack.append([0, cur, []])
                cur = cur.arg
                continue
            value = _container(cur, [])
        else:
            value = _decode_atom(r, cur)
        while stack:
            frame = stack[-1]
            kind = frame[0]
            if kind == 0:
                frame[2].append(value)
                if r.bit():
                    cur = frame[1].arg
                    break
                stack.pop()
                value = _container(frame[1], frame[2])
            elif kind == 1:
                stack[-1] = [2, value]
                cur = frame[1]
                break
            else:
                stack.pop()
                value = BuiltinPair(frame[1], value)
        else:
            return value


def _container(uni: UniApply, items: list) -> Constant:
    """A list or array constant of type ``uni`` holding ``items``."""
    sample = None if items else sample_constant(uni.arg)
    if uni.fun is DefaultUni.ProtoArray:
        return BuiltinArray(items, sample)
    return BuiltinList(items, sample)


def _decode_atom(r: _Reader, uni: DefaultUni) -> Constant:
    """The ``Flat`` instance of one atomic built-in type."""
    if uni is DefaultUni.Integer:
        return BuiltinInteger(r.integer())
    if uni is DefaultUni.ByteString:
        return BuiltinByteString(r.bytestring())
    if uni is DefaultUni.Bool:
        return BuiltinBool(r.bit())
    if uni is DefaultUni.Unit:
        return BuiltinUnit()
    if uni is DefaultUni.String:
        return BuiltinString(r.text())
    if uni is DefaultUni.Data:
        raw = r.bytestring()
        # FlatViaSerialise: a byte string, then ``deserialiseOrFail`` running
        # ``decodeData``. ``deserialiseOrFail`` stops at the end of the first
        # CBOR item and ignores any bytes after it, so this is
        # ``decode_data_at`` with the end offset discarded, not the
        # leftover-rejecting ``decode_data``.
        try:
            return data_codec.decode_data_at(raw, 0)[0]
        except data_codec.DataDecodeError as exc:
            raise FlatDecodeError(str(exc)) from None
    if uni is DefaultUni.Value:
        return _decode_value_constant(r)
    if uni is DefaultUni.BLS12_381_G1_Element:
        raise FlatDecodeError(
            "Flat decoding is not supported for objects of type bls12_381_G1_element: "
            "use bls12_381_G1_uncompress on a bytestring instead."
        )
    if uni is DefaultUni.BLS12_381_G2_Element:
        raise FlatDecodeError(
            "Flat decoding is not supported for objects of type bls12_381_G2_element: "
            "use bls12_381_G2_uncompress on a bytestring instead."
        )
    if uni is DefaultUni.BLS12_381_MlResult:
        raise FlatDecodeError(
            "Flat decoding is not supported for objects of type bls12_381_mlresult"
        )
    # ProtoList/ProtoArray/ProtoPair are never of kind * on their own.
    raise AssertionError(f"unreachable: atom {uni!r} of kind other than *")


def _decode_key(r: _Reader) -> bytes:
    """``Flat K``: a byte string of at most 32 bytes."""
    b = r.bytestring()
    if not is_key(b):
        raise FlatDecodeError(f"Invalid Value key: {list(b)}")
    return b


def _decode_value_constant(r: _Reader) -> BuiltinValue:
    """``Flat Value``: nested flat lists, then ``buildValueWith``."""
    outer: list[tuple[bytes, list[tuple[bytes, int]]]] = []
    while r.bit():
        currency = _decode_key(r)
        inner: list[tuple[bytes, int]] = []
        while r.bit():
            token = _decode_key(r)
            q = r.integer()
            if not is_quantity(q):  # Flat Quantity
                raise FlatDecodeError(
                    f"Quantity out of signed 128-bit integer bounds: {q}"
                )
            inner.append((token, q))
        outer.append((currency, inner))
    try:
        return BuiltinValue(build_value_with("Value Flat decoder", outer).entries)
    except ValueBuildError as exc:
        raise FlatDecodeError(str(exc)) from None


# --- compatibility ---------------------------------------------------------------------


def unzigzag(value: int, signed: bool):
    """Undo zigzag encoding (``zagZig``) of a natural number."""
    if not signed:
        return value
    return (value >> 1) ^ -(value & 1)


class UplcDeserializer:
    """Decode a program from a string of ``'0'``/``'1'`` bits (the pre-1.4 interface).

    :meth:`read_program` returns the program with de Bruijn indices, as
    before; it tolerates trailing bits, which :meth:`has_trailing_data`
    reports. New code should call :func:`decode_program` on bytes.
    """

    def __init__(self, bits: str):
        self._bits = bits
        self._trailing = False

    def read_program(self) -> Program:
        n = len(self._bits)
        padded = self._bits + "0" * (-n % 8)
        data = int(padded, 2).to_bytes(len(padded) // 8, "big") if padded else b""
        strict_ok = True
        try:
            program = decode_program(data, named=False)
        except FlatDecodeError:
            strict_ok = False
            program = decode_program(data, named=False, allow_trailing=True)
        self._trailing = not strict_ok
        return program

    def finalize(self):
        """Compatibility no-op: :meth:`read_program` consumes the closing filler."""

    def has_trailing_data(self) -> bool:
        return self._trailing
