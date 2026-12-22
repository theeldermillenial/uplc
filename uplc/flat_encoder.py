from ast import NodeVisitor
from .ast import *


def _int_to_bits(x: int):
    return bin(x)[2:]


class BitWriter:
    """
    BitWriter turns a string of '0's and '1's into a list of bytes.
    Finalization pads the bits using '0*1' if not yet aligned with the byte boundary.
    """

    def __init__(self):
        self._parts = []
        self._n = 0

    @property
    def length(self):
        """Number of bits written so far"""
        return self._n

    def write(self, bit_chars):
        """
        Write a string of '0's and '1's to the BitWriter.
        :param bit_chars: string
        """
        assert all(
            c in ("0", "1") for c in bit_chars
        ), "did pass invalid value to write in bitwriter"

        self._parts.append(bit_chars)
        self._n += len(bit_chars)

    def write_fixed_width_int(self, i: int, width: int):
        """
        Write an integer with fixed width (number of bits)
        :param i: int
        :param width: int
        """
        self.write(self.pad_zeroes(_int_to_bits(i), width))

    def write_nibble(self, nibble: int):
        """
        Write a nibble to the BitWriter.
        :param nibble: int
        """
        self.write_fixed_width_int(nibble, 4)

    def write_byte(self, byte: int):
        """
        Write a byte to the BitWriter.
        :param byte: int
        """
        self.write_fixed_width_int(byte, 8)

    def write_bytes(self, byts: bytes):
        """
        Write a bytestring to the BitWriter.
        :param bytes: bytearray
        """
        self.pad_to_byte_boundary(True)
        n = len(byts)
        pos = 0
        while pos < n:
            n_chunk = min(n - pos, 255)
            self.write_byte(n_chunk)
            for byte in byts[pos : pos + n_chunk]:
                self.write_byte(byte)
            pos += n_chunk
        self.write_byte(0)

    @staticmethod
    def pad_zeroes(s, n):
        return s.zfill(n)

    def pad_to_byte_boundary(self, force=False):
        """
        Add padding to the BitWriter in order to align with the byte boundary.
        If 'force == True' then 8 bits are added if the BitWriter is already aligned.
        :param force: bool
        """
        n_pad = 0
        if self._n % 8 != 0:
            n_pad = 8 - self._n % 8
        elif force:
            n_pad = 8

        if n_pad != 0:
            padding = ["0"] * n_pad
            padding[n_pad - 1] = "1"

            self._parts.append("".join(padding))
            self._n += n_pad

    def finalize(self, force=True):
        """
        Pads the BitWriter to align with the byte boundary and returns the resulting bytes.
        :param force: bool - force padding (will add one byte if already aligned)
        :return: list[int]
        """
        self.pad_to_byte_boundary(force)

        chars = "".join(self._parts)

        bytes_list = []

        for i in range(0, len(chars), 8):
            byte_chars = chars[i : i + 8]
            byte = int(byte_chars, 2)

            bytes_list.append(byte)

        return bytes(bytes_list)

    def write_int(self, i: int, signed: bool):
        i = int(i)
        assert signed or i >= 0, f"Tried to encode unsigned int {i} but is negative"
        zigzagged = zigzag(i, signed)
        bitstring = pad_zeroes(_int_to_bits(zigzagged), 7)

        # split every 7th
        parts = list(chunkstring(bitstring, 7))
        parts.reverse()

        # write all but the last
        for chunk in parts[:-1]:
            self.write("1" + chunk)
        # write the last
        self.write("0" + parts[-1])


def zigzag(i: int, signed: bool):
    """Zigzag-encode an integer"""
    if not signed:
        return i
    else:
        if i < 0:
            return 2 * (-i) - 1
        else:
            return 2 * i


def chunkstring(string, length):
    """Chunk a string into parts of fixed length"""
    return (string[0 + i : length + i] for i in range(0, len(string), length))


def pad_zeroes(bits, n):
    """Prepends zeroes to a bit-string so that 'len(result) == n'."""
    if len(bits) % n != 0:
        n_pad = n - (len(bits) % n)
        bits = n_pad * "0" + bits
    return bits


class FlatEncodingVisitor(NodeVisitor):
    def __init__(self, bw: typing.Optional[BitWriter] = None):
        self.bit_writer = BitWriter() if bw is None else bw

    def visit_Program(self, n: Program):
        for i in n.version:
            self.bit_writer.write_int(i, signed=False)
        self.visit(n.term)

    def visit_Variable(self, n: Variable):
        self.bit_writer.write("0000")
        # this requires the deBrujin encoding rather than the actual variable name
        self.bit_writer.write_int(int(n.name), signed=False)

    def visit_Delay(self, n: Delay):
        self.bit_writer.write("0001")
        self.visit(n.term)

    def visit_Lambda(self, n: Lambda):
        self.bit_writer.write("0010")
        self.visit(n.term)

    def visit_Apply(self, n: Apply):
        self.bit_writer.write("0011")
        self.visit(n.f)
        self.visit(n.x)

    def visit_Constant(self, n: Constant):
        self.bit_writer.write("0100")
        self.bit_writer.write("1")
        ConstantTypeFlatEncodingVisitor(self.bit_writer).visit(n)
        self.bit_writer.write("0")
        ConstantValueFlatEncodingVisitor(self.bit_writer).visit(n)

    def visit_Force(self, n: Force):
        self.bit_writer.write("0101")
        self.visit(n.term)

    def visit_Error(self, n: Error):
        self.bit_writer.write("0110")

    def visit_Constr(self, n: Constr):
        self.bit_writer.write("1000")
        self.bit_writer.write_int(n.tag, False)
        self.visit_list(n.fields)

    def visit_Case(self, n: Case):
        self.bit_writer.write("1001")
        self.visit(n.scrutinee)
        self.visit_list(n.branches)

    def visit_list(self, n: List[AST]):
        for v in n:
            self.bit_writer.write("1")
            self.visit(v)
        self.bit_writer.write("0")

    def visit_BuiltIn(self, n: BuiltIn):
        self.bit_writer.write("0111")
        # write index of uplc builtin
        index = n.builtin.value
        self.bit_writer.write_fixed_width_int(index, width=7)

    def visit_BuiltinUnit(self, n: BuiltinUnit):
        self.visit_Constant(n)

    def visit_BuiltinBool(self, n: BuiltinBool):
        self.visit_Constant(n)

    def visit_BuiltinInteger(self, n: BuiltinInteger):
        self.visit_Constant(n)

    def visit_BuiltinByteString(self, n: BuiltinByteString):
        self.visit_Constant(n)

    def visit_BuiltinString(self, n: BuiltinString):
        self.visit_Constant(n)

    def visit_BuiltinPair(self, n: BuiltinPair):
        self.visit_Constant(n)

    def visit_BuiltinList(self, n: BuiltinList):
        self.visit_Constant(n)

    def visit_PlutusData(self, n: PlutusData):
        self.visit_Constant(n)

    def visit_PlutusInteger(self, n: PlutusInteger):
        self.visit_Constant(n)

    def visit_PlutusByteString(self, n: PlutusByteString):
        self.visit_Constant(n)

    def visit_PlutusList(self, n: PlutusList):
        self.visit_Constant(n)

    def visit_PlutusMap(self, n: PlutusMap):
        self.visit_Constant(n)

    def visit_PlutusConstr(self, n: PlutusConstr):
        self.visit_Constant(n)


class ConstantValueFlatEncodingVisitor(NodeVisitor):
    def __init__(self, bw: typing.Optional[BitWriter] = None):
        self.bit_writer = BitWriter() if bw is None else bw

    def visit_BuiltinUnit(self, n: BuiltinUnit):
        pass

    def visit_BuiltinBool(self, n: BuiltinBool):
        self.bit_writer.write(str(int(n.value)))

    def visit_BuiltinInteger(self, n: BuiltinInteger):
        self.bit_writer.write_int(n.value, signed=True)

    def visit_BuiltinByteString(self, n: BuiltinByteString):
        self.bit_writer.write_bytes(n.value)

    def visit_BuiltinString(self, n: BuiltinString):
        self.bit_writer.write_bytes(n.value.encode("utf8"))

    def visit_BuiltinPair(self, n: BuiltinPair):
        self.visit(n.l_value)
        self.visit(n.r_value)

    def visit_BuiltinList(self, n: BuiltinList):
        for v in n.values:
            self.bit_writer.write("1")
            self.visit(v)
        self.bit_writer.write("0")

    def visit_PlutusData(self, n: PlutusData):
        self.bit_writer.write_bytes(plutus_cbor_dumps(n))

    def visit_PlutusInteger(self, n: PlutusInteger):
        self.visit_PlutusData(n)

    def visit_PlutusByteString(self, n: PlutusByteString):
        self.visit_PlutusData(n)

    def visit_PlutusList(self, n: PlutusList):
        self.visit_PlutusData(n)

    def visit_PlutusMap(self, n: PlutusMap):
        self.visit_PlutusData(n)

    def visit_PlutusConstr(self, n: PlutusConstr):
        self.visit_PlutusData(n)


class ConstantTypeFlatEncodingVisitor(NodeVisitor):
    def __init__(self, bw: typing.Optional[BitWriter] = None):
        self.bit_writer = BitWriter() if bw is None else bw

    def visit_BuiltinUnit(self, n: BuiltinUnit):
        self.bit_writer.write_nibble(3)

    def visit_BuiltinBool(self, n: BuiltinBool):
        self.bit_writer.write_nibble(4)

    def visit_BuiltinInteger(self, n: BuiltinInteger):
        self.bit_writer.write_nibble(0)

    def visit_BuiltinByteString(self, n: BuiltinByteString):
        self.bit_writer.write_nibble(1)

    def visit_BuiltinString(self, n: BuiltinString):
        self.bit_writer.write_nibble(2)

    def visit_BuiltinPair(self, n: BuiltinPair):
        self.bit_writer.write_nibble(7)
        self.bit_writer.write("1")
        self.bit_writer.write_nibble(7)
        self.bit_writer.write("1")
        self.bit_writer.write_nibble(6)
        self.bit_writer.write("1")
        self.visit(n.l_value)
        self.bit_writer.write("1")
        self.visit(n.r_value)

    def visit_BuiltinList(self, n: BuiltinList):
        self.bit_writer.write_nibble(7)
        self.bit_writer.write("1")
        self.bit_writer.write_nibble(5)
        self.bit_writer.write("1")
        self.visit(n.sample_value)

    def visit_PlutusData(self, n: PlutusData):
        self.bit_writer.write_nibble(8)

    def visit_PlutusInteger(self, n: PlutusInteger):
        self.visit_PlutusData(n)

    def visit_PlutusByteString(self, n: PlutusByteString):
        self.visit_PlutusData(n)

    def visit_PlutusList(self, n: PlutusList):
        self.visit_PlutusData(n)

    def visit_PlutusMap(self, n: PlutusMap):
        self.visit_PlutusData(n)

    def visit_PlutusConstr(self, n: PlutusConstr):
        self.visit_PlutusData(n)


# --- the iterative, byte-based encoder ---------------------------------------------------
#
# Ported from SteelSwap/vibe-node (#183,
# packages/vibe-cardano/src/vibe/cardano/plutus/core/flat.py@0bd9fdc);
# released under the MIT licence by the copyright holder for inclusion in uplc.
#
# Haskell (plutus-core 1.71.0.0): ``encodeTerm``/``encodeProgram`` in
# ``UntypedPlutusCore.Core.Instance.Flat``, the ``Flat`` instances in
# ``PlutusCore.FlatInstances`` and ``PlutusCore.Value``, and the ``flat``
# library's ``Encoder.Prim``/``Encoder.Strict``. It emits the canonical
# encoding (minimal integers, a minimal final filler, 255-byte chunks), which
# is what Haskell produces, and never recurses on the input's depth.
# :func:`uplc.tools.flatten` uses it; the visitors above are kept for
# compatibility.

from .universe import (  # noqa: E402
    CONSTANT_TAG_WIDTH,
    DefaultUni,
    UniApply,
    constant_uni,
    encode_uni,
)

_TERM_TAG_WIDTH = 4
_BUILTIN_TAG_WIDTH = 7
_WORD64_MAX = 2**64 - 1


class FlatEncodeError(ValueError):
    """The value has no flat encoding (Haskell raises ``error`` in ``encode``)."""


class _Writer:
    """A big-endian bit sink."""

    __slots__ = ("cur", "out", "used")

    def __init__(self) -> None:
        self.out = bytearray()
        self.cur = 0
        self.used = 0

    def bits(self, n: int, v: int) -> None:
        """``eBits n v``: the low ``n`` bits of ``v``, most significant first."""
        while n > 0:
            take = min(n, 8 - self.used)
            n -= take
            chunk = (v >> n) & ((1 << take) - 1)
            self.cur = (self.cur << take) | chunk
            self.used += take
            if self.used == 8:
                self.out.append(self.cur)
                self.cur = 0
                self.used = 0

    def bit(self, b: bool) -> None:
        """``eTrue``/``eFalse``."""
        self.bits(1, 1 if b else 0)

    def filler(self) -> None:
        """``eFiller``: zero bits then a one bit, ending on a byte boundary."""
        self.bits(8 - self.used, 1)

    def varint(self, n: int) -> None:
        """``varWord``/``eIntegralW``: 7-bit groups, low first, continuation bit on all but the last."""
        while True:
            low = n & 0x7F
            n >>= 7
            if n:
                self.bits(8, low | 0x80)
            else:
                self.bits(8, low)
                return

    def word64(self, n: int) -> None:
        """``eWord64``."""
        if not 0 <= n <= _WORD64_MAX:
            raise FlatEncodeError(f"{n} does not fit in a Word64")
        self.varint(n)

    def natural(self, n: int) -> None:
        """``eNatural``."""
        if n < 0:
            raise FlatEncodeError(f"{n} is not a Natural")
        self.varint(n)

    def integer(self, i: int) -> None:
        """``eInteger = eIntegralF . zigZag``."""
        self.varint((i << 1) if i >= 0 else ((-i << 1) - 1))

    def bytestring(self, b: bytes) -> None:
        """``eBytes``: a filler, then 255-byte chunks, then a zero byte (canonical form)."""
        self.filler()
        out = self.out
        for i in range(0, len(b), 255):
            chunk = b[i : i + 255]
            out.append(len(chunk))
            out += chunk
        out.append(0)

    def finish(self) -> bytes:
        """The output; only valid after a final filler (byte aligned)."""
        assert self.used == 0
        return bytes(self.out)


def encode_program(program: Program, *, named: bool = True) -> bytes:
    """Flat-encode a program: ``flat (UnrestrictedProgram program)`` (the bytes inside the CBOR wrapper).

    ``named=True`` (the default) resolves variable names to de Bruijn indices
    on the fly (a free variable raises
    :class:`~uplc.transformer.debrujin_variables.FreeVariableError`);
    ``named=False`` expects ``Variable.name`` to be the index already.
    Raises :class:`FlatEncodeError` for values without a flat encoding
    (BLS12-381 elements), as Haskell's ``encode`` raises ``error``.
    """
    w = _Writer()
    major, minor, patch = program.version
    w.natural(major)
    w.natural(minor)
    w.natural(patch)
    _encode_term(w, program.term, named)
    w.filler()  # postAligned
    return w.finish()


def encode_term(term, *, named: bool = True) -> bytes:
    """Flat-encode a bare term (no version header), padded with a final filler.

    Not a Haskell serialisation format: uplc's optimisers use it to compare
    the encoded size of sub-terms and to key equal sub-terms (``flatten`` of a
    non-``Program``). BLS12-381 constants, which have no flat encoding, are
    therefore given a stand-in here: the compressed point for G1/G2 elements,
    and an identity key for a Miller-loop result (it has no byte form, and
    two distinct results must never share a key).
    """
    w = _Writer()
    _encode_term(w, term, named, measure=True)
    w.filler()
    return w.finish()


_CONS = object()
_NIL = object()
_LEAVE = object()


def _encode_term(w: _Writer, term, named: bool, measure: bool = False) -> None:
    """``encodeTerm`` in pre-order with an explicit stack."""
    from .transformer.debrujin_variables import FreeVariableError

    stack: list = [term]
    depth = 0
    positions: dict = {}
    while stack:
        t = stack.pop()
        if t is _CONS:
            w.bit(True)
            continue
        if t is _NIL:
            w.bit(False)
            continue
        if type(t) is tuple and t[0] is _LEAVE:
            positions[t[1]].pop()
            depth -= 1
            continue
        if isinstance(t, (BoundStateLambda, BoundStateDelay)) and t.state:
            t = t.discharge()
        if isinstance(t, Variable):
            w.bits(_TERM_TAG_WIDTH, 0)
            if named:
                bound = positions.get(t.name)
                if not bound:
                    raise FreeVariableError(f"Variable {t.name} is never assigned")
                w.word64(depth - bound[-1] + 1)
            else:
                w.word64(int(t.name))
        elif isinstance(t, BoundStateDelay):
            w.bits(_TERM_TAG_WIDTH, 1)
            stack.append(t.term)
        elif isinstance(t, BoundStateLambda):
            w.bits(_TERM_TAG_WIDTH, 2)
            if named:
                depth += 1
                positions.setdefault(t.var_name, []).append(depth)
                stack.append((_LEAVE, t.var_name))
            stack.append(t.term)
        elif isinstance(t, Apply):
            w.bits(_TERM_TAG_WIDTH, 3)
            stack.append(t.x)
            stack.append(t.f)
        elif isinstance(t, Constant):
            w.bits(_TERM_TAG_WIDTH, 4)
            _encode_constant(w, t, measure)
        elif isinstance(t, Force):
            w.bits(_TERM_TAG_WIDTH, 5)
            stack.append(t.term)
        elif isinstance(t, Error):
            w.bits(_TERM_TAG_WIDTH, 6)
        elif isinstance(t, ForcedBuiltIn):
            if t.bound_arguments:
                # A partially applied builtin (an evaluation result): its
                # term form, as ForcedBuiltIn.dumps prints it.
                stack.append(
                    Apply(
                        ForcedBuiltIn(
                            t.builtin, t.applied_forces, t.bound_arguments[:-1]
                        ),
                        t.bound_arguments[-1],
                    )
                )
                continue
            if t.applied_forces > 0:
                stack.append(Force(ForcedBuiltIn(t.builtin, t.applied_forces - 1, [])))
                continue
            w.bits(_TERM_TAG_WIDTH, 7)
            w.bits(_BUILTIN_TAG_WIDTH, t.builtin.value)
        elif isinstance(t, Constr):
            w.bits(_TERM_TAG_WIDTH, 8)
            w.word64(t.tag)
            _push_list(stack, t.fields)
        elif isinstance(t, Case):
            w.bits(_TERM_TAG_WIDTH, 9)
            _push_list(stack, t.branches)
            stack.append(t.scrutinee)
        else:
            raise FlatEncodeError(f"not a term: {t!r}")


def _push_list(stack: list, items) -> None:
    """Schedule ``encodeListWith``: a 1 bit before each item, a 0 bit at the end."""
    stack.append(_NIL)
    for item in reversed(items):
        stack.append(item)
        stack.append(_CONS)


def _encode_constant(w: _Writer, c: Constant, measure: bool = False) -> None:
    """``encode (Some (ValueOf uni x))``: the type tag list, then the value."""
    for tag in encode_uni(constant_uni(c)):
        w.bit(True)
        w.bits(CONSTANT_TAG_WIDTH, tag)
    w.bit(False)
    # Iterative over nested lists, arrays and pairs.
    stack: list = [c]
    while stack:
        x = stack.pop()
        if x is _CONS:
            w.bit(True)
            continue
        if x is _NIL:
            w.bit(False)
            continue
        if isinstance(x, BuiltinPair):
            stack.append(x.r_value)
            stack.append(x.l_value)
        elif isinstance(x, (BuiltinList, BuiltinArray)):
            stack.append(_NIL)
            for elem in reversed(x.values):
                stack.append(elem)
                stack.append(_CONS)
        else:
            _encode_atom(w, x, measure)


def _encode_atom(w: _Writer, x: Constant, measure: bool = False) -> None:
    if isinstance(x, PlutusData):
        w.bytestring(plutus_cbor_dumps(x))
    elif isinstance(x, BuiltinBool):
        w.bit(bool(x.value))
    elif isinstance(x, BuiltinInteger):
        w.integer(x.value)
    elif isinstance(x, BuiltinByteString):
        w.bytestring(x.value)
    elif isinstance(x, BuiltinString):
        w.bytestring(x.value.encode("utf-8"))
    elif isinstance(x, BuiltinUnit):
        pass
    elif isinstance(x, BuiltinValue):
        for currency, tokens in x.entries:
            w.bit(True)
            w.bytestring(currency)
            for token, q in tokens:
                w.bit(True)
                w.bytestring(token)
                w.integer(q)
            w.bit(False)
        w.bit(False)
    elif measure and isinstance(
        x, (BuiltinBLS12381G1Element, BuiltinBLS12381G2Element)
    ):
        w.bytestring(x.value.compress())
    elif measure and isinstance(x, BuiltinBLS12381Mlresult):
        w.bytestring(id(x.value).to_bytes(8, "little"))
    else:
        raise FlatEncodeError(
            f"Flat encoding is not supported for objects of type {x.typestring()}"
        )
