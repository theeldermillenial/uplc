import dataclasses
import enum
import functools
import json
import logging
import sys
import typing
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum, auto
import hashlib
from itertools import zip_longest
from typing import List, Any, Dict, Union

import bitarray
import cbor2
import frozendict
from bitstring import BitArray
from frozenlist2 import frozenlist
import nacl.bindings
import nacl.exceptions
from Crypto.Hash import keccak
from Crypto.Hash.RIPEMD160 import RIPEMD160Hash

from . import value as _value

# libsecp256k1 and blst are loaded (or the import fails) in uplc.crypto_libs,
# mirroring plutus-core's with-crypto build: see that module.
from . import crypto_libs as _crypto
from .crypto_libs import pysecp256k1, schnorrsig

BlstP1Element = _crypto.pyblst.BlstP1Element
BlstP2Element = _crypto.pyblst.BlstP2Element
BlstFP12Element = _crypto.pyblst.BlstFP12Element

if hasattr(sys, "set_int_max_str_digits"):
    # Plutus integers have no size limit; in semantics variants A-C and F-G
    # they can exceed 2^262143 (78914 decimal digits), which must still parse
    # and print.
    sys.set_int_max_str_digits(0)
else:
    pass  # Python <= 3.10


class IndefiniteList:
    """Items that CBOR-encode as an indefinite-length array (with :func:`default_encoder`).

    Only used by the legacy :meth:`PlutusData.to_cbor` representation; the
    ``Data`` codec in :mod:`uplc.data_codec` does not need it. Deliberately not
    a ``list`` subclass: cbor2 encodes list subclasses as plain arrays without
    consulting the ``default`` hook.
    """

    __slots__ = ("items",)

    def __init__(self, items=()):
        self.items = list(items)

    def __iter__(self):
        return iter(self.items)

    def __len__(self):
        return len(self.items)

    def __getitem__(self, item):
        return self.items[item]

    def __eq__(self, other):
        if isinstance(other, IndefiniteList):
            return self.items == other.items
        return NotImplemented

    def __hash__(self):
        return hash(tuple(self.items))

    def freeze(self):
        """Compatibility no-op (the pycardano class of the same name had it)."""
        return self


IndefiniteFrozenList = IndefiniteList


class UPLCDialect(enum.Enum):
    LegacyAiken = "legacy-aiken"
    Plutus = "plutus"


_LOGGER = logging.getLogger(__name__)


class AST:
    _fields = []

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        raise NotImplementedError()

    def ex_mem(self) -> int:
        """The memory consumption of this element"""
        raise NotImplementedError()


@dataclass(frozen=True)
class Constant(AST):
    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return f"(con {self.typestring(dialect=dialect)} {self.valuestring(dialect=dialect)})"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        raise NotImplementedError()

    def typestring(self, dialect=UPLCDialect.Plutus):
        raise NotImplementedError()


@dataclass(frozen=True)
class BuiltinUnit(Constant):
    def typestring(self, dialect=UPLCDialect.Plutus):
        return "unit"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return "()"

    def ex_mem(self) -> int:
        return 1


@dataclass(frozen=True)
class BuiltinBool(Constant):
    value: bool

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "bool"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return str(self.value)

    def ex_mem(self) -> int:
        return 1


@dataclass(frozen=True)
class BuiltinInteger(Constant):
    value: int

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "integer"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return str(self.value)

    def ex_mem(self) -> int:
        if self.value == 0:
            return 1
        return ((self.value.bit_length() - 1) // 64) + 1

    def __add__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to add two non-builtin-integers"
        return BuiltinInteger(self.value + other.value)

    def __sub__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to sub two non-builtin-integers"
        return BuiltinInteger(self.value - other.value)

    def __mul__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to mul two non-builtin-integers"
        return BuiltinInteger(self.value * other.value)

    def __floordiv__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to floordiv two non-builtin-integers"
        return BuiltinInteger(self.value // other.value)

    def __mod__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to mod two non-builtin-integers"
        return BuiltinInteger(self.value % other.value)

    def __neg__(self):
        return BuiltinInteger(-self.value)

    def __eq__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to eq two non-builtin-integers"
        return BuiltinBool(self.value == other.value)

    def __le__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to le two non-builtin-integers"
        return BuiltinBool(self.value <= other.value)

    def __lt__(self, other):
        assert isinstance(
            other, BuiltinInteger
        ), "Trying to lt two non-builtin-integers"
        return BuiltinBool(self.value < other.value)


@dataclass(frozen=True)
class BuiltinByteString(Constant):
    value: bytes

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "bytestring"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return f"#{self.value.hex()}"

    def ex_mem(self) -> int:
        if not self.value:
            return 1
        return ((len(self.value) - 1) // 8) + 1

    def __add__(self, other):
        assert isinstance(
            other, BuiltinByteString
        ), "Trying to add two non-builtin-bytestrings"
        return BuiltinByteString(self.value + other.value)

    def __len__(self):
        return BuiltinInteger(len(self.value))

    def __eq__(self, other):
        assert isinstance(
            other, BuiltinByteString
        ), "Trying to eq two non-builtin-bytestrings"
        return BuiltinBool(self.value == other.value)

    def __le__(self, other):
        assert isinstance(
            other, BuiltinByteString
        ), "Trying to le two non-builtin-bytestrings"
        return BuiltinBool(self.value <= other.value)

    def __lt__(self, other):
        assert isinstance(
            other, BuiltinByteString
        ), "Trying to lt two non-builtin-bytestrings"
        return BuiltinBool(self.value < other.value)

    def __getitem__(self, item):
        if isinstance(item, BuiltinInteger):
            # indexByteString: ``BS.indexMaybe``, fails outside [0, length).
            if not 0 <= item.value < len(self.value):
                raise BuiltinEvaluationFailure("Index out of bounds")
            return BuiltinInteger(self.value[item.value])
        raise NotImplementedError()

    def decode(self, *args):
        return BuiltinString(self.value.decode("utf8"))


@dataclass(frozen=True)
class BuiltinString(Constant):
    value: str

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "string"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        escaped = self.value.encode("unicode_escape").decode()
        if '"' in escaped:
            escaped = escaped.replace('"', '\\"')
        return f'"{escaped}"'

    def ex_mem(self) -> int:
        return len(self.value)

    def __add__(self, other):
        assert isinstance(other, BuiltinString), "Can only add two bytestrings"
        return BuiltinString(self.value + other.value)

    def __eq__(self, other):
        assert isinstance(
            other, BuiltinString
        ), "Can only compare two bytestrings for equality"
        return BuiltinBool(self.value == other.value)

    def encode(self, *args):
        return BuiltinByteString(self.value.encode())


@dataclass(frozen=True)
class BuiltinBLS12381G1Element(Constant):
    value: BlstP1Element

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "bls12_381_G1_element"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return f"0x{self.value.compress().hex()}"

    def __getstate__(self):
        return self.value.compress()

    def __setstate__(self, state):
        object.__setattr__(self, "value", BlstP1Element.uncompress(state))

    def ex_mem(self) -> int:
        # based on https://github.com/IntersectMBO/plutus/blob/2ccdd22919e930b5b12d19ad8a934aa586734554/plutus-core/plutus-core/src/PlutusCore/Evaluation/Machine/ExMemoryUsage.hs#L333
        return 18


@dataclass(frozen=True)
class BuiltinBLS12381G2Element(Constant):
    value: BlstP2Element

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "bls12_381_G2_element"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return f"0x{self.value.compress().hex()}"

    def ex_mem(self) -> int:
        return 36


@dataclass(frozen=True)
class BuiltinBLS12381Mlresult(Constant):
    value: BlstFP12Element

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "bls12_381_mlresult"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return "<opaque>"

    def ex_mem(self) -> int:
        return 72


@dataclass(frozen=True)
class BuiltinPair(Constant):
    l_value: Constant
    r_value: Constant

    def typestring(self, dialect=UPLCDialect.Plutus):
        if dialect == UPLCDialect.LegacyAiken:
            return f"pair<{self.l_value.typestring(dialect=dialect)}, {self.r_value.typestring(dialect=dialect)}>"
        return f"(pair {self.l_value.typestring(dialect=dialect)} {self.r_value.typestring(dialect=dialect)})"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        if dialect == UPLCDialect.LegacyAiken:
            return f"[{self.l_value.valuestring(dialect=dialect)}, {self.r_value.valuestring(dialect=dialect)}]"
        return f"({self.l_value.valuestring(dialect=dialect)}, {self.r_value.valuestring(dialect=dialect)})"

    def ex_mem(self) -> int:
        # instance ExMemoryUsage (a, b): maxBound (ExMemoryUsage.hs:200-206,
        # plutus-core 1.71.0.0). No pair builtin has a size-dependent cost.
        return (1 << 63) - 1

    def __getitem__(self, item):
        if isinstance(item, int):
            if item == 0:
                return self.l_value
            elif item == 1:
                return self.r_value
        raise ValueError()


@dataclass(frozen=True, init=False)
class BuiltinList(Constant):
    values: List[Constant]
    # dirty hack to handle the type of empty lists
    sample_value: Constant

    def __init__(self, values, sample_value=None):
        object.__setattr__(self, "values", frozenlist(values))
        if not values:
            assert (
                sample_value is not None
            ), "Need to provide a sample value for empty lists to infer the type"
            object.__setattr__(self, "sample_value", sample_value)
        else:
            object.__setattr__(self, "sample_value", values[0])

    def typestring(self, dialect=UPLCDialect.Plutus):
        if dialect == UPLCDialect.LegacyAiken:
            return f"list<{self.sample_value.typestring(dialect=dialect)}>"
        return f"(list {self.sample_value.typestring(dialect=dialect)})"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return f"[{', '.join(v.valuestring(dialect=dialect) for v in self.values)}]"

    def ex_mem(self) -> int:
        # instance ExMemoryUsage [a]: the length of the list
        # (PlutusCore/Evaluation/Machine/ExMemoryUsage.hs:222-228, plutus-core 1.71.0.0).
        return len(self.values)

    def __add__(self, other):
        assert isinstance(other, BuiltinList), "Can only append two lists"
        assert (
            other.typestring() == self.typestring()
        ), f"Expected {self.typestring()} but got {other.typestring()}"
        return BuiltinList(self.values + other.values)

    def __eq__(self, other):
        assert isinstance(other, BuiltinList), "Can only compare two lists"
        return self.values == other.values

    def __getitem__(self, item):
        if isinstance(item, int):
            return self.values[item]
        elif isinstance(item, slice):
            return BuiltinList(self.values[item], self.sample_value)


@dataclass(frozen=True, init=False, eq=False)
class BuiltinArray(Constant):
    """A constant of type ``(array a)`` (``DefaultUniArray``, builtin batch 6).

    Haskell: ``Data.Vector.Strict.Vector`` in ``PlutusCore.Default.Universe``.
    Like :class:`BuiltinList`, it carries its element type as a sample
    element. In flat, an array is encoded as a list.
    """

    values: List[Constant]
    sample_value: Constant

    def __init__(self, values, sample_value=None):
        object.__setattr__(self, "values", frozenlist(values))
        if not values:
            assert (
                sample_value is not None
            ), "Need to provide a sample value for empty arrays to infer the type"
            object.__setattr__(self, "sample_value", sample_value)
        else:
            object.__setattr__(self, "sample_value", values[0])

    def typestring(self, dialect=UPLCDialect.Plutus):
        if dialect == UPLCDialect.LegacyAiken:
            return f"array<{self.sample_value.typestring(dialect=dialect)}>"
        return f"(array {self.sample_value.typestring(dialect=dialect)})"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return f"[{', '.join(v.valuestring(dialect=dialect) for v in self.values)}]"

    def ex_mem(self) -> int:
        # instance ExMemoryUsage (Vector a): the number of elements.
        return len(self.values)

    def __eq__(self, other):
        if not isinstance(other, BuiltinArray):
            return NotImplemented
        return self.values == other.values and self.typestring() == other.typestring()

    def __hash__(self):
        return hash((BuiltinArray, tuple(self.values)))

    def __getitem__(self, item):
        return self.values[item]


@dataclass(frozen=True)
class BuiltinValue(Constant):
    """A constant of type ``value`` (``PlutusCore.Value.Value``, builtin batch 6).

    ``entries`` is ``((currency, ((token, quantity), ...)), ...)`` in strictly
    ascending key order; build one with :func:`uplc.value.build_value_with`,
    which enforces Haskell's invariants.
    """

    entries: tuple = ()

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "value"

    def valuestring(self, dialect=UPLCDialect.Plutus):
        return (
            "["
            + ", ".join(
                f"(#{c.hex()}, ["
                + ", ".join(f"(#{t.hex()}, {q})" for t, q in tokens)
                + "])"
                for c, tokens in self.entries
            )
            + "]"
        )

    def ex_mem(self) -> int:
        # instance ExMemoryUsage Value: Value.totalSize, the number of entries.
        return sum(len(tokens) for _, tokens in self.entries)


@dataclass(frozen=True)
class PlutusData(Constant):
    # Equality, hashing and the memory measure are iterative
    # (uplc.data_codec): Data can be nested deeper than Python's recursion limit.
    def __eq__(self, other):
        if not isinstance(other, PlutusData):
            return NotImplemented
        return _data_codec.data_eq(self, other)

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    def __hash__(self):
        return _data_codec.data_hash(self)

    def dumps(self, dialect=UPLCDialect.Plutus):
        internal_string = self.valuestring(dialect=dialect)
        if dialect == UPLCDialect.Plutus:
            internal_string = f"({internal_string})"
        return f"(con data {internal_string})"

    def valuestring(self, dialect=UPLCDialect.Plutus) -> str:
        if dialect == UPLCDialect.LegacyAiken:
            return f"#{plutus_cbor_dumps(self).hex()}"
        return f"{self.plutus_valuestring()}"

    def plutus_valuestring(self):
        raise NotImplementedError

    def typestring(self, dialect=UPLCDialect.Plutus):
        return "data"

    def to_cbor(self) -> Any:
        """Returns a CBOR encodable representation of this object"""
        raise NotImplementedError

    def to_json(self) -> dict:
        """Returns a JSON encodable representation of this object"""
        raise NotImplementedError

    def ex_mem(self) -> int:
        """``ExMemoryUsage Data`` (``sizeData``), computed iteratively."""
        return _data_codec.memory_usage(self)

    def d_ex_mem(self) -> int:
        """Ex-Mem without the constant 4 cost for deconstruction"""
        return self.ex_mem() - 4


@dataclass(frozen=True, eq=False)
class PlutusAtomic(PlutusData):
    value: Any

    def to_cbor(self):
        return self


@dataclass(frozen=True, eq=False)
class PlutusInteger(PlutusAtomic):
    value: int

    def to_json(self):
        return {"int": self.value}

    def plutus_valuestring(self):
        return f"I {self.value}"

    def d_ex_mem(self) -> int:
        return BuiltinInteger(self.value).ex_mem()


@dataclass(frozen=True, eq=False)
class PlutusByteString(PlutusAtomic):
    value: bytes

    def to_json(self):
        return {"bytes": self.value.hex()}

    def plutus_valuestring(self):
        return f"B #{self.value.hex()}"

    def d_ex_mem(self) -> int:
        return BuiltinByteString(self.value).ex_mem()


@dataclass(frozen=True, eq=False)
class PlutusList(PlutusData):
    value: Union[List[PlutusData], frozenlist]

    def __post_init__(self):
        object.__setattr__(self, "value", frozenlist(self.value))

    def to_cbor(self):
        return frozenlist([d.to_cbor() for d in self.value])

    def to_json(self):
        return {"list": [v.to_json() for v in self.value]}

    def plutus_valuestring(self):
        return _data_valuestring(self)

    def d_ex_mem(self) -> int:
        return sum(v.ex_mem() for v in self.value)


@dataclass(frozen=True, eq=False)
class PlutusMap(PlutusData):
    """Plutus Data map — preserves duplicate keys and insertion order.

    Haskell ref: PlutusCore.Data.Map stores [(Data, Data)], an ordered
    list of key-value pairs that may contain duplicate keys.

    The value is stored as a tuple of (key, value) pairs, not a dict,
    to preserve duplicates. This matches the Haskell Data type.
    """

    value: Union[
        Dict[PlutusData, PlutusData],
        "frozendict.frozendict",
        tuple,  # tuple of (key, value) pairs — canonical form
    ]

    def __post_init__(self):
        # Normalize to tuple of pairs to preserve duplicates
        v = self.value
        if isinstance(v, (dict, frozendict.frozendict)):
            # Convert dict to tuple of pairs (loses duplicate info from dict,
            # but at least we have a consistent internal representation)
            pairs = tuple((k, v_) for k, v_ in v.items())
        elif isinstance(v, (list, tuple)):
            # Already a sequence of pairs
            pairs = tuple(v)
        else:
            pairs = tuple(v)
        object.__setattr__(self, "value", pairs)

    def items(self):
        """Iterate over (key, value) pairs, preserving duplicates."""
        return iter(self.value)

    def to_cbor(self):
        # Handled specially by default_encoder to preserve duplicate keys.
        # This fallback is for contexts that don't use default_encoder.
        return frozendict.frozendict(
            {k.to_cbor(): v.to_cbor() for k, v in self.items()}
        )

    def to_json(self):
        return {"map": [{"k": k.to_json(), "v": v.to_json()} for k, v in self.items()]}

    def plutus_valuestring(self):
        return _data_valuestring(self)

    def d_ex_mem(self) -> int:
        return sum(v.ex_mem() + k.ex_mem() for k, v in self.items())


@dataclass(frozen=True, eq=False)
class PlutusConstr(PlutusData):
    constructor: int
    fields: Union[List[PlutusData], frozenlist]

    def __post_init__(self):
        object.__setattr__(self, "fields", frozenlist(self.fields))

    def to_cbor(self):
        if self.fields:
            fields = IndefiniteFrozenList([f.to_cbor() for f in self.fields])
        else:
            fields = []
        if 0 <= self.constructor < 7:
            return cbor2.CBORTag(self.constructor + 121, fields)
        elif 7 <= self.constructor < 128:
            return cbor2.CBORTag((self.constructor - 7) + 1280, fields)
        else:
            return cbor2.CBORTag(102, [self.constructor, fields])

    def to_json(self):
        return {
            "constructor": self.constructor,
            "fields": [v.to_json() for v in self.fields],
        }

    def plutus_valuestring(self):
        return _data_valuestring(self)

    def d_ex_mem(self) -> int:
        return sum(v.ex_mem() for v in self.fields)


def _push_separated(stack: list, items, close: str) -> None:
    """Schedule ``items`` joined by ``", "`` and then ``close``."""
    stack.append(close)
    for i in range(len(items) - 1, -1, -1):
        stack.append(items[i])
        if i:
            stack.append(", ")


def _data_valuestring(d: PlutusData) -> str:
    """The textual form of a ``Data`` value, without recursion (any depth)."""
    parts: List[str] = []
    stack: list = [d]
    while stack:
        t = stack.pop()
        if type(t) is str:
            parts.append(t)
        elif isinstance(t, PlutusList):
            parts.append("List [")
            _push_separated(stack, t.value, "]")
        elif isinstance(t, PlutusConstr):
            parts.append(f"Constr {t.constructor} [")
            _push_separated(stack, t.fields, "]")
        elif isinstance(t, PlutusMap):
            parts.append("Map [")
            pairs = []
            for k, v in t.items():
                pairs.append(_MapPair(k, v))
            _push_separated(stack, pairs, "]")
        elif isinstance(t, _MapPair):
            parts.append("(")
            stack.append(")")
            stack.append(t.value)
            stack.append(", ")
            stack.append(t.key)
        else:
            parts.append(t.plutus_valuestring())
    return "".join(parts)


class _MapPair:
    __slots__ = ("key", "value")

    def __init__(self, key, value):
        self.key = key
        self.value = value


def _int_to_bytes(x: int):
    return x.to_bytes((x.bit_length() + 7) // 8, byteorder="big")


def default_encoder(
    encoder: cbor2.CBOREncoder, value: Union[PlutusData, IndefiniteList]
):
    """A cbor2 ``default`` hook that encodes PlutusData objects.

    A ``PlutusData`` value is written with :func:`uplc.data_codec.encode_data`
    (byte-for-byte ``PlutusCore.Data.encodeData``); the other branches serve
    the legacy :meth:`PlutusData.to_cbor` representation.
    """
    if isinstance(value, PlutusData) and type(value) is not PlutusData:
        encoder.write(_data_codec.encode_data(value))
        return
    if isinstance(value, IndefiniteList):
        # Currently, cbor2 doesn't support indefinite list, therefore we need special
        # handling here to explicitly write header (b'\x9f'), each body item, and footer (b'\xff') to
        # the output bytestring.
        encoder.write(b"\x9f")
        for item in value:
            encoder.encode(item)
        encoder.write(b"\xff")
        return
    if isinstance(value, frozendict.frozendict):
        encoder.encode(dict(value))
        return
    if isinstance(value, frozenlist):
        encoder.encode(list(value))
        return
    if not isinstance(value, PlutusData):
        raise NotImplementedError(f"Can not encode type {type(value)}")
    # PlutusMap: write CBOR map directly to preserve duplicate keys
    if isinstance(value, PlutusMap):
        pairs = tuple((k.to_cbor(), v.to_cbor()) for k, v in value.items())
        n = len(pairs)
        # Write definite-length CBOR map header (major type 5)
        if n < 24:
            encoder.write(bytes([0xA0 | n]))
        elif n < 0x100:
            encoder.write(b"\xb8" + n.to_bytes(1, "big"))
        elif n < 0x10000:
            encoder.write(b"\xb9" + n.to_bytes(2, "big"))
        else:
            encoder.write(b"\xba" + n.to_bytes(4, "big"))
        for k, v in pairs:
            encoder.encode(k)
            encoder.encode(v)
        return
    value = value.to_cbor()
    if isinstance(value, PlutusByteString):
        # the encoder can not handle indefinite length arrays, but the plutus standard
        # requires encoding bytes as indefinite byte sequence where each chunk is at most 64 bytes long
        byts = value.value
    elif isinstance(value, PlutusInteger):
        if -(2**64) < value.value < 2**64 - 1:
            encoder.encode(value.value)
            return
        if value.value >= 0:
            byts = _int_to_bytes(value.value)
            encoder.write(b"\xc2")
        else:
            byts = _int_to_bytes(-value.value - 1)
            encoder.write(b"\xc3")
    else:
        encoder.encode(value)
        return
    if len(byts) < 64:
        encoder.encode(byts)
        return
    encoder.write(b"\x5f")
    max_chunk_len = 64
    n = len(byts)
    pos = 0
    while pos < n:
        n_chunk = min(n - pos, max_chunk_len)
        chunk = byts[pos : pos + n_chunk]
        encoder.encode(chunk)
        pos += n_chunk
    encoder.write(b"\xff")


def plutus_cbor_dumps(x):
    """CBOR-encode ``x``; a ``PlutusData`` value is encoded exactly as Haskell's ``encodeData``."""
    if isinstance(x, PlutusData):
        return _data_codec.encode_data(x)
    return cbor2.dumps(x, default=default_encoder)


def data_from_cbortag(cbor) -> PlutusData:
    if isinstance(cbor, cbor2.CBORTag):
        if 121 <= cbor.tag <= 121 + 6:
            constructor = cbor.tag - 121
            fields = cbor.value
        elif 1280 <= cbor.tag <= 1280 + (127 - 7):
            constructor = cbor.tag - 1280 + 7
            fields = cbor.value
        elif cbor.tag == 102:
            constructor, fields = cbor.value
        else:
            raise ValueError(f"Invalid cbor with tag {cbor.tag}")
        fields = frozenlist(list(map(data_from_cbortag, fields)))
        return PlutusConstr(constructor, fields)
    if isinstance(cbor, int):
        return PlutusInteger(cbor)
    if isinstance(cbor, bytes):
        return PlutusByteString(cbor)
    if isinstance(cbor, list) or isinstance(cbor, IndefiniteList):
        entries = frozenlist(list(map(data_from_cbortag, cbor)))
        return PlutusList(entries)
    if isinstance(cbor, dict):
        # Preserve key-value pairs as tuple (dict may have lost duplicates
        # during CBOR decoding, but at least we normalize the internal form)
        return PlutusMap(
            tuple((data_from_cbortag(k), data_from_cbortag(v)) for k, v in cbor.items())
        )
    raise NotImplementedError(f"Unknown cbor type notation in {cbor}")


def data_from_cbor(cbor: bytes) -> PlutusData:
    """Decode plutus-core CBOR into ``PlutusData`` exactly as Haskell's ``decodeData``.

    Duplicate map keys are kept in order, the 64-byte bytestring limit applies,
    any nesting depth decodes, and trailing bytes are rejected
    (:func:`uplc.data_codec.decode_data`). Raises
    :class:`uplc.data_codec.DataDecodeError` (a ``ValueError``).
    """
    return _data_codec.decode_data(cbor)


def data_from_json_dict(d: dict) -> PlutusData:
    if not isinstance(d, dict):
        raise ValueError("Expected a dictionary")
    if "constructor" in d:
        assert isinstance(
            d["constructor"], int
        ), "Expected integer in 'constructor' field"
        assert isinstance(d["fields"], list), "Expected a list in 'fields' field"
        fields = frozenlist([data_from_json_dict(f) for f in d["fields"]])
        return PlutusConstr(d["constructor"], fields)
    if "int" in d:
        assert (
            isinstance(d["int"], int) and round(d["int"]) == d["int"]
        ), "Expected integer in 'int' field"
        return PlutusInteger(d["int"])
    if "bytes" in d:
        assert isinstance(d["bytes"], str), "Expected bytes in 'bytes' field"
        try:
            return PlutusByteString(bytes.fromhex(d["bytes"]))
        except ValueError as e:
            raise ValueError("Invalid hex string in 'bytes' field") from e
    if "list" in d:
        assert isinstance(d["list"], list), "Expected a list in 'list' field"
        entries = frozenlist(list(map(data_from_json_dict, d["list"])))
        return PlutusList(entries)
    if "map" in d:
        assert isinstance(
            d["map"], list
        ), "Expected a list in 'map' field (entries are dicts with field 'k' and 'v')"
        return PlutusMap(
            tuple(
                (data_from_json_dict(m["k"]), data_from_json_dict(m["v"]))
                for m in d["map"]
            )
        )
    raise NotImplementedError(f"Unknown JSON notation in {d}")


def data_from_json(json_string: str) -> PlutusData:
    try:
        raw_datum = json.loads(json_string)
        return data_from_json_dict(raw_datum)
    except json.JSONDecodeError as e:
        raise ValueError("Invalid JSON") from e
    except KeyError as e:
        raise ValueError(f"Invalid PlutusData JSON, expected key {e}") from e
    except Exception as e:
        raise ValueError(f"Invalid PlutusData JSON, {e}") from e


def plutus_json_dumps(x: PlutusData):
    return json.dumps(x.to_json())


class ConstantType(Enum):
    integer = auto()
    bytestring = auto()
    string = auto()
    unit = auto()
    bool = auto()
    pair = auto()
    list = auto()
    data = auto()


# As found in https://plutonomicon.github.io/plutonomicon/builtin-functions
# NOTE it is crucial that the values matches table C.3 in the plutus core spec
# https://ci.iog.io/build/1230997/download/1/plutus-core-specification.pdf
class BuiltInFun(Enum):
    # Integers
    AddInteger = 0
    SubtractInteger = 1
    MultiplyInteger = 2
    DivideInteger = 3
    QuotientInteger = 4
    RemainderInteger = 5
    ModInteger = 6
    EqualsInteger = 7
    LessThanInteger = 8
    LessThanEqualsInteger = 9
    # Bytestrings
    AppendByteString = 10
    ConsByteString = 11
    SliceByteString = 12
    LengthOfByteString = 13
    IndexByteString = 14
    EqualsByteString = 15
    LessThanByteString = 16
    LessThanEqualsByteString = 17
    # Cryptography and hashes
    Sha2_256 = 18
    Sha3_256 = 19
    Blake2b_256 = 20
    # Keccak_256 = 71
    # Blake2b_224 = 72
    VerifyEd25519Signature = 21  # formerly verifySignature
    VerifyEcdsaSecp256k1Signature = 52
    VerifySchnorrSecp256k1Signature = 53
    # Strings
    AppendString = 22
    EqualsString = 23
    EncodeUtf8 = 24
    DecodeUtf8 = 25
    # Bool
    IfThenElse = 26
    # Unit
    ChooseUnit = 27
    # Tracing
    Trace = 28
    # Pairs
    FstPair = 29
    SndPair = 30
    # Lists
    ChooseList = 31
    MkCons = 32
    HeadList = 33
    TailList = 34
    NullList = 35
    # Data
    ChooseData = 36
    ConstrData = 37
    MapData = 38
    ListData = 39
    IData = 40
    BData = 41
    UnConstrData = 42
    UnMapData = 43
    UnListData = 44
    UnIData = 45
    UnBData = 46
    EqualsData = 47
    SerialiseData = 51
    # Misc monomorphized constructors
    MkPairData = 48
    MkNilData = 49
    MkNilPairData = 50
    # BLS Builtins
    Bls12_381_G1_Add = 54
    Bls12_381_G1_Neg = 55
    Bls12_381_G1_ScalarMul = 56
    Bls12_381_G1_Equal = 57
    Bls12_381_G1_Compress = 58
    Bls12_381_G1_Uncompress = 59
    Bls12_381_G1_HashToGroup = 60
    Bls12_381_G2_Add = 61
    Bls12_381_G2_Neg = 62
    Bls12_381_G2_ScalarMul = 63
    Bls12_381_G2_Equal = 64
    Bls12_381_G2_Compress = 65
    Bls12_381_G2_Uncompress = 66
    Bls12_381_G2_HashToGroup = 67
    Bls12_381_MillerLoop = 68
    Bls12_381_MulMlResult = 69
    Bls12_381_FinalVerify = 70
    Keccak_256 = 71
    Blake2b_224 = 72
    IntegerToByteString = 73
    ByteStringToInteger = 74
    AndByteString = 75
    OrByteString = 76
    XorByteString = 77
    ComplementByteString = 78
    ReadBit = 79
    WriteBits = 80
    ReplicateByte = 81
    ShiftByteString = 82
    RotateByteString = 83
    CountSetBits = 84
    FindFirstSetBit = 85
    Ripemd_160 = 86
    # Tags 87-105 ported from SteelSwap/vibe-node (#183,
    # packages/vibe-cardano/src/vibe/cardano/plutus/core/default_fun.py@0bd9fdc);
    # released under the MIT licence by the copyright holder for inclusion in uplc.
    # Batch 6 (van Rossem, protocol version 11)
    ExpModInteger = 87
    DropList = 88
    LengthOfArray = 89
    ListToArray = 90
    IndexArray = 91
    Bls12_381_G1_MultiScalarMul = 92
    Bls12_381_G2_MultiScalarMul = 93
    InsertCoin = 94
    LookupCoin = 95
    UnionValue = 96
    ValueContains = 97
    ValueData = 98
    UnValueData = 99
    ScaleValue = 100
    # Batch 7 (implemented in plutus 1.71 but not enabled at any protocol
    # version; decodable as names only)
    MultiIndexArray = 101
    Policies = 102
    AssetCount = 103
    KeepPolicies = 104
    DropPolicies = 105


def show_int(n: int) -> str:
    """Decimal text of ``n`` for an error message, whatever ``sys.set_int_max_str_digits`` is.

    This module lifts Python's limit on integer-to-text conversion at import
    (above). A host process may lower it again; an error message must then
    still be built, so a failing script stays a script failure.
    """
    try:
        return str(n)
    except ValueError:
        return f"<integer of {n.bit_length()} bits>"


class BuiltinTypeError(RuntimeError):
    """A builtin argument is not of the type its denotation unlifts (an evaluation failure)."""


class BuiltinEvaluationFailure(RuntimeError):
    """A builtin denotation failed (``BuiltinFailure``, PlutusCore/Builtin/Result.hs).

    The machine turns it into an operational ``CekEvaluationFailure``
    (``builtinErrorToEvaluationError BuiltinEvaluationFailure``, Cek/Internal.hs:522-523).
    """


def typechecked(*typs):
    """Check the argument types of a builtin denotation before running it.

    Haskell fails a builtin application whose argument does not unlift to the
    denotation's type (``readKnown``). This raises :class:`BuiltinTypeError`
    explicitly, so the check also holds under ``python -O``.
    """

    def typecheck_decorator(fun):
        def check(args):
            for i, (arg, typ) in enumerate(zip(args, typs)):
                if not isinstance(arg, typ):
                    raise BuiltinTypeError(
                        f"Argument {i} has invalid type, expected type {typ.__name__} got {type(arg).__name__}"
                    )

        # The machine reads a denotation's arity from ``__code__.co_argcount``,
        # so the wrapper keeps a fixed positional signature.
        if len(typs) == 1:

            def wrapped_fun(a1):
                check((a1,))
                return fun(a1)

        elif len(typs) == 2:

            def wrapped_fun(a1, a2):
                check((a1, a2))
                return fun(a1, a2)

        elif len(typs) == 3:

            def wrapped_fun(a1, a2, a3):
                check((a1, a2, a3))
                return fun(a1, a2, a3)

        elif len(typs) == 4:

            def wrapped_fun(a1, a2, a3, a4):
                check((a1, a2, a3, a4))
                return fun(a1, a2, a3, a4)

        elif len(typs) == 5:

            def wrapped_fun(a1, a2, a3, a4, a5):
                check((a1, a2, a3, a4, a5))
                return fun(a1, a2, a3, a4, a5)

        elif len(typs) == 6:

            def wrapped_fun(a1, a2, a3, a4, a5, a6):
                check((a1, a2, a3, a4, a5, a6))
                return fun(a1, a2, a3, a4, a5, a6)

        else:
            raise NotImplementedError("Too many arguments")
        # The machine unlifts the arguments to these types before costing the
        # application, as Haskell unlifts every argument before it spends the
        # builtin's cost (PlutusCore/Builtin/Meaning.hs:242-260), except where
        # ``uplc.builtin_semantics._UNLIFT_TYPES`` gives the Haskell type
        # (``SomeConstant`` arguments, lists of a concrete element type).
        wrapped_fun.arg_types = typs
        return wrapped_fun

    return typecheck_decorator


@typechecked(BuiltinBool, AST, AST)
def _IfThenElse(i, t, e):
    return t if i.value else e


@typechecked(PlutusData, AST, AST, AST, AST, AST)
def _ChooseData(d, v, w, x, y, z):
    if isinstance(d, PlutusConstr):
        return v
    if isinstance(d, PlutusMap):
        return w
    if isinstance(d, PlutusList):
        return x
    if isinstance(d, PlutusInteger):
        return y
    if isinstance(d, PlutusByteString):
        return z


@typechecked(BuiltinByteString, BuiltinByteString, BuiltinByteString)
def verify_ed25519(pk: BuiltinByteString, m: BuiltinByteString, s: BuiltinByteString):
    """``verifyEd25519Signature`` (PlutusCore/Crypto/Ed25519.hs:23-45).

    ``rawDeserialiseVerKeyDSIGN @Ed25519DSIGN`` takes exactly 32 bytes and
    ``rawDeserialiseSigDSIGN`` exactly 64, checked in that order; anything else
    fails the builtin. libsodium's verification then decides True or False.
    """
    if len(pk.value) != 32:
        raise BuiltinEvaluationFailure(
            "Ed25519 signature verification: Invalid verification key."
        )
    if len(s.value) != 64:
        raise BuiltinEvaluationFailure(
            "Ed25519 signature verification: Invalid signature."
        )
    try:
        nacl.bindings.crypto_sign_open(s.value + m.value, pk.value)
        return BuiltinBool(True)
    except nacl.exceptions.BadSignatureError:
        return BuiltinBool(False)


def _secp256k1_parse(parse, data: bytes, loc: str, what: str):
    """Run a libsecp256k1 parse; a rejection fails the builtin with ``loc: what``.

    cardano-crypto-class's ``rawDeserialise*DSIGN`` returns ``Nothing`` when the
    C parse returns 0, and the plutus-core builtin turns that into a failure.
    """
    try:
        return parse(data)
    except pysecp256k1.Libsecp256k1Exception as e:
        raise BuiltinEvaluationFailure(f"{loc}: {what}") from e


_ECDSA_LOC = "ECDSA SECP256k1 signature verification"
_SCHNORR_LOC = "Schnorr SECP256k1 signature verification"


@typechecked(BuiltinByteString, BuiltinByteString, BuiltinByteString)
def verify_ecdsa_secp256k1(
    pk: BuiltinByteString, m: BuiltinByteString, s: BuiltinByteString
):
    """``verifyEcdsaSecp256k1Signature`` (PlutusCore/Crypto/Secp256k1.hs:44-65).

    The checks run in Haskell's order, each failing the builtin:

    1. ``rawDeserialiseVerKeyDSIGN @EcdsaSecp256k1DSIGN``: exactly 33 bytes
       (``SECP256K1_ECDSA_PUBKEY_BYTES``, cardano-crypto-class
       SECP256K1/Constants.hsc:25), so a 65-byte uncompressed key fails even
       though libsecp256k1 would parse it, then ``secp256k1_ec_pubkey_parse``;
    2. ``rawDeserialiseSigDSIGN``: exactly 64 bytes, then
       ``secp256k1_ecdsa_signature_parse_compact`` (r or s not below the group
       order fails);
    3. ``toMessageHash``: exactly 32 bytes.

    Then ``secp256k1_ecdsa_verify`` decides True or False; it returns False
    for a non-normalised (high s) signature, in both implementations.
    """
    _crypto.require_secp256k1("verifyEcdsaSecp256k1Signature")
    if len(pk.value) != 33:
        raise BuiltinEvaluationFailure(f"{_ECDSA_LOC}: Invalid verification key.")
    pubkey = _secp256k1_parse(
        pysecp256k1.ec_pubkey_parse, pk.value, _ECDSA_LOC, "Invalid verification key."
    )
    if len(s.value) != 64:
        raise BuiltinEvaluationFailure(f"{_ECDSA_LOC}: Invalid signature.")
    sig = _secp256k1_parse(
        pysecp256k1.ecdsa_signature_parse_compact,
        s.value,
        _ECDSA_LOC,
        "Invalid signature.",
    )
    if len(m.value) != 32:
        raise BuiltinEvaluationFailure(f"{_ECDSA_LOC}: Invalid message hash.")
    return BuiltinBool(pysecp256k1.ecdsa_verify(sig, pubkey, m.value))


@typechecked(BuiltinByteString, BuiltinByteString, BuiltinByteString)
def verify_schnorr_secp256k1(
    pk: BuiltinByteString, m: BuiltinByteString, s: BuiltinByteString
):
    """``verifySchnorrSecp256k1Signature`` (PlutusCore/Crypto/Secp256k1.hs:87-106).

    1. ``rawDeserialiseVerKeyDSIGN @SchnorrSecp256k1DSIGN``: exactly 32 bytes
       (``SECP256K1_SCHNORR_PUBKEY_BYTES``), then
       ``secp256k1_xonly_pubkey_parse`` (cardano-crypto-class
       DSIGN/SchnorrSecp256k1.hs:189-201);
    2. ``rawDeserialiseSigDSIGN``: exactly 64 bytes, with no parse
       (SchnorrSecp256k1.hs:208-211).

    The message has any length. ``secp256k1_schnorrsig_verify`` decides True
    or False.
    """
    _crypto.require_secp256k1("verifySchnorrSecp256k1Signature")
    if len(pk.value) != 32:
        raise BuiltinEvaluationFailure(f"{_SCHNORR_LOC}: Invalid verification key.")
    pubkey = _secp256k1_parse(
        _crypto.extrakeys.xonly_pubkey_parse,
        pk.value,
        _SCHNORR_LOC,
        "Invalid verification key.",
    )
    if len(s.value) != 64:
        raise BuiltinEvaluationFailure(f"{_SCHNORR_LOC}: Invalid signature.")
    return BuiltinBool(schnorrsig.schnorrsig_verify(s.value, m.value, pubkey))


def _bls_uncompress(element_type, blst_class, size: int, op: str):
    """``bls12_381_G{1,2}_uncompress``: ``blsUncompress`` (cardano-crypto-class
    EllipticCurve/BLS12_381/Internal.hs:949-963) fails with
    ``BLST_BAD_ENCODING`` unless the input is exactly the compressed size (48
    bytes for G1, 96 for G2; PlutusCore/Crypto/BLS12_381/G1.hs:206-207,
    G2.hs:163-164), then on a bad encoding, then on a point outside the
    subgroup (blst does the last two)."""

    @typechecked(BuiltinByteString)
    def uncompress(x: BuiltinByteString):
        _crypto.require_bls12_381(op)
        if len(x.value) != size:
            raise BuiltinEvaluationFailure(f"{op}: BLST_BAD_ENCODING")
        return element_type(blst_class.uncompress(x.value))

    return uncompress


def _bls_hash_to_group(element_type, blst_class, op: str):
    """``bls12_381_G{1,2}_hashToGroup``: a DST longer than 255 bytes fails with
    ``HashToCurveDstTooBig`` (PlutusCore/Crypto/BLS12_381/G1.hs:177-181,
    G2.hs:135-139); otherwise blst hashes the message."""

    @typechecked(BuiltinByteString, BuiltinByteString)
    def hash_to_group(msg: BuiltinByteString, dst: BuiltinByteString):
        _crypto.require_bls12_381(op)
        if len(dst.value) > 255:
            raise BuiltinEvaluationFailure(f"{op}: HashToCurveDstTooBig")
        return element_type(blst_class.hash_to_group(msg.value, dst.value))

    return hash_to_group


def _quot(a, b):
    return a // b if (a * b > BuiltinInteger(0)).value else (a + (-a % b)) // b


@typechecked(BuiltinList)
def _TailList(xs: BuiltinList):
    if xs.values == []:
        raise BuiltinEvaluationFailure("Can not tailList on an empty list")
    return xs[1:]


def _MkCons(x, xs):
    # mkCons fails unless the element has the list's element type (Builtins.hs:1695-1713).
    if not isinstance(xs, BuiltinList):
        raise BuiltinTypeError("Can only cons onto a list")
    if not isinstance(x, Constant) or x.typestring() != xs.sample_value.typestring():
        raise BuiltinTypeError("Can only cons elements of the same type")
    return BuiltinList([x] + list(xs.values), xs.sample_value)


def _data_list(xs: AST, name: str) -> list:
    """Unlift a ``[Data]`` argument: any other list type fails."""
    if not isinstance(xs, BuiltinList) or not isinstance(xs.sample_value, PlutusData):
        raise BuiltinTypeError(f"{name}: expected a list of data")
    return list(xs.values)


def _MapData(x):
    # mapDataDenotation :: [(Data, Data)] -> Data (Builtins.hs:1778-1784)
    if (
        not isinstance(x, BuiltinList)
        or not isinstance(x.sample_value, BuiltinPair)
        or not isinstance(x.sample_value.l_value, PlutusData)
        or not isinstance(x.sample_value.r_value, PlutusData)
    ):
        raise BuiltinTypeError("mapData: expected a list of pairs of data")
    return PlutusMap(tuple((p.l_value, p.r_value) for p in x.values))


def _int_to_bytestring_endianness(
    endianness: BuiltinBool, width: BuiltinInteger, integer: BuiltinInteger
):
    width = width.value
    if not 0 <= width <= 8192:
        raise BuiltinEvaluationFailure(f"Invalid width {width} (0 <= w < 8192)")
    integer = integer.value
    if not 0 <= integer < 256**8192:
        raise BuiltinEvaluationFailure(
            f"Too large value to convert {integer} (0 <= integer < 256**8192)"
        )
    if width == 0:
        width = (integer.bit_length() + 7) // 8
    endianness = "big" if endianness.value else "little"
    return BuiltinByteString(integer.to_bytes(width, byteorder=endianness))


def _bytestring_to_int_endianness(
    endianness: BuiltinBool, bytestring: BuiltinByteString
):
    endianness = "big" if endianness.value else "little"
    return BuiltinInteger(int.from_bytes(bytestring.value, byteorder=endianness))


def _map_bytes_trunc(foo, fill):
    # implements the extending/truncating of and/or/xor
    def ext_trunc_logic(switch, x, y):
        x, y = x.value, y.value
        if switch.value:
            res = bytes(foo(xi, yi) for xi, yi in zip_longest(x, y, fillvalue=fill))
        else:
            # perform operation on bytes individually truncated to shorter sequence
            res = bytes(foo(xi, yi) for xi, yi in zip(x, y))
        return BuiltinByteString(res)

    return ext_trunc_logic


def _shift_bytes(raw_data: BuiltinByteString, shift_amount: BuiltinInteger):
    # library allows bitops and preserves original len
    data = BitArray(raw_data.value)
    if not data:
        # shifting empty bitstring results in empty bitstring
        return raw_data

    # Perform the left shift if shift > 0
    if shift_amount.value >= 0:
        shifted_value = data << shift_amount.value
    else:
        shifted_value = data >> -shift_amount.value

    # Convert the shifted integer back to bytes
    shifted_bytes = shifted_value.bytes

    return BuiltinByteString(shifted_bytes)


def _rotate_bytes(raw_data: BuiltinByteString, shift_amount: BuiltinInteger):
    # library allows bitops and preserves original len
    data = BitArray(raw_data.value)
    if not data:
        # shifting empty bitstring results in empty bitstring
        return raw_data

    # Perform the left shift if shift > 0
    if shift_amount.value >= 0:
        data.rol(shift_amount.value)
    else:
        data.ror(-shift_amount.value)

    # Convert the shifted integer back to bytes
    shifted_bytes = data.bytes

    return BuiltinByteString(shifted_bytes)


def _count_set_bits(bytestring: BuiltinByteString):
    # Convert bytes to a binary string and count '1's
    return BuiltinInteger(BitArray(bytestring.value).count(1))


def _find_first_set_bit(bytestring: BuiltinByteString):
    for byte_index, byte in enumerate(reversed(bytestring.value)):
        # Check each bit in the byte
        for bit_index in range(8):
            if byte & (1 << bit_index):
                # Return the position of the first set bit
                return BuiltinInteger(byte_index * 8 + bit_index)
    # If no set bit is found, return -1
    return BuiltinInteger(-1)


def _read_bit(bytestring: BuiltinByteString, pos: BuiltinInteger):
    bits = bitarray.bitarray()
    bits.frombytes(bytestring.value)
    if not 0 <= pos.value < len(bits):
        raise BuiltinEvaluationFailure("Invalid index")
    return BuiltinBool(bool(bits[len(bits) - pos.value - 1]))


def _write_bits(bytestring: BuiltinByteString, poss: BuiltinList, val: BuiltinBool):
    # writeBitsD :: BS.ByteString -> [Integer] -> Bool -> ... (Builtins.hs:2217-2247)
    if not isinstance(poss.sample_value, BuiltinInteger):
        raise BuiltinTypeError("writeBits: expected a list of integers")
    bits = bitarray.bitarray()
    bits.frombytes(bytestring.value)
    for i, pos in enumerate(poss.values):
        if not 0 <= pos.value < len(bits):
            raise BuiltinEvaluationFailure(
                f"{i}th index invalid: {show_int(pos.value)}"
            )
        bits[len(bits) - pos.value - 1] = val.value
    return BuiltinByteString(bits.tobytes())


def _replicate_bytes(length: BuiltinInteger, val: BuiltinInteger):
    if not 0 <= length.value <= 8192:
        raise BuiltinEvaluationFailure(
            "Invalid length of requested bytestring (must be between 0 and 8192)"
        )
    if not 0 <= val.value <= 255:
        raise BuiltinEvaluationFailure(
            "Invalid byte value to fill into bytestring (must be between 0 and 255)"
        )
    return BuiltinByteString(bytes([val.value] * length.value))


# --- Builtin batch 6 (flat tags 87-100) ---------------------------------------------
#
# Denotations from ``PlutusCore.Default.Builtins`` (``toBuiltinMeaning``,
# plutus-core 1.71.0.0, plutus-core/plutus-core/src/PlutusCore/Default/Builtins.hs:2332-2499),
# ``PlutusCore.Crypto.ExpMod``, ``PlutusCore.Crypto.BLS12_381.G1``/``G2`` and
# ``PlutusCore.Value``. A ``fail`` raises; the machine turns it into an evaluation
# failure. Size measures for costing live in ``uplc.machine.BUILTIN_ARGUMENT_MEASURES``.

#: ``maxBound :: Int`` / ``minBound :: Int`` (Int64): the range an ``Int`` argument unlifts from.
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
#: ``maxBoundI`` / ``minBoundI`` of ``PlutusCore.Crypto.ExpMod`` (Crypto/ExpMod.hs:37-50).
_EXP_MOD_MAX = (1 << 8191) - 1
_EXP_MOD_MIN = -(1 << 8191)
#: ``msmScalarLb`` / ``msmScalarUb`` (PlutusCore/Crypto/BLS12_381/Bounds.hs:16-23):
#: scalars of at most 64 words (4096 bits, two's complement).
_MSM_SCALAR_MIN = -(2**4095)
_MSM_SCALAR_MAX = 2**4095 - 1


def _unlift_int(i: BuiltinInteger) -> int:
    """Unlift an ``Integer`` constant to ``Int``: fails outside the Int64 range."""
    if not _INT64_MIN <= i.value <= _INT64_MAX:
        raise BuiltinEvaluationFailure(
            f"Integer {show_int(i.value)} does not fit in an Int"
        )
    return i.value


@typechecked(BuiltinInteger, BuiltinInteger, BuiltinInteger)
def _exp_mod_integer(b: BuiltinInteger, e: BuiltinInteger, m: BuiltinInteger):
    """``expModInteger`` (Builtins.hs:2332-2345) and ``expMod`` (Crypto/ExpMod.hs:17-35)."""
    b, e, m = b.value, e.value, m.value
    if m < 0:
        raise BuiltinEvaluationFailure("expModInteger: negative modulus")
    if m <= 0 or m > _EXP_MOD_MAX:
        raise BuiltinEvaluationFailure("expMod: invalid modulus")
    if m == 1:
        return BuiltinInteger(0)
    if b == 0 and e < 0:
        raise BuiltinEvaluationFailure(f"expMod: 0 is not invertible modulo {m}")
    if not (_EXP_MOD_MIN <= b <= _EXP_MOD_MAX and _EXP_MOD_MIN <= e <= _EXP_MOD_MAX):
        raise BuiltinEvaluationFailure("expMod: out of bounds")
    try:
        # integerPowMod#: b^e mod m in [0, m); a negative e inverts b first.
        return BuiltinInteger(pow(b, e, m))
    except ValueError:
        raise BuiltinEvaluationFailure(
            f"expMod: {b} is not invertible modulo {m}"
        ) from None


@typechecked(BuiltinInteger, BuiltinList)
def _drop_list(n: BuiltinInteger, xs: BuiltinList):
    """``dropList`` (Builtins.hs:2346-2395): ``drop n``; ``n <= 0`` keeps the list."""
    k = n.value
    if k <= 0:
        return xs
    return BuiltinList(list(xs.values[k:]), xs.sample_value)


@typechecked(BuiltinArray)
def _length_of_array(xs: BuiltinArray):
    """``lengthOfArray`` (Builtins.hs:2396-2403)."""
    return BuiltinInteger(len(xs.values))


@typechecked(BuiltinList)
def _list_to_array(xs: BuiltinList):
    """``listToArray`` (Builtins.hs:2404-2412): the same elements, as an array of the same type."""
    return BuiltinArray(list(xs.values), xs.sample_value)


@typechecked(BuiltinArray, BuiltinInteger)
def _index_array(xs: BuiltinArray, i: BuiltinInteger):
    """``indexArray`` (Builtins.hs:2413-2427): ``vec !? n``; out of bounds fails."""
    n = _unlift_int(i)
    if not 0 <= n < len(xs.values):
        raise BuiltinEvaluationFailure("Array index out of bounds")
    return xs.values[n]


def _multi_scalar_mul(point_cls, zero, name):
    """``BLS12_381.G{1,2}.multiScalarMul`` (Crypto/BLS12_381/G1.hs:211-214, G2.hs:168-171).

    Every scalar (also those past the shorter list) must be within the 4096-bit
    bound; then ``sum (zipWith scalarMul scalars points)``, the identity if
    either list is empty.
    """

    @typechecked(BuiltinList, BuiltinList)
    def msm(scalars: BuiltinList, points: BuiltinList):
        if not isinstance(scalars.sample_value, BuiltinInteger):
            raise BuiltinTypeError(f"{name}: expected a list of integers")
        if not isinstance(points.sample_value, point_cls):
            raise BuiltinTypeError(f"{name}: expected a list of {point_cls.__name__}")
        for s in scalars.values:
            if not _MSM_SCALAR_MIN <= s.value <= _MSM_SCALAR_MAX:
                raise BuiltinEvaluationFailure(
                    f"Scalar exceeds 512-byte bound for {name}"
                )
        acc = zero()
        for s, p in zip(scalars.values, points.values):
            acc = acc + p.value.scalar_mul(s.value)
        return point_cls(acc)

    return msm


@typechecked(BuiltinByteString, BuiltinByteString, BuiltinInteger, BuiltinValue)
def _insert_coin(
    c: BuiltinByteString, t: BuiltinByteString, q: BuiltinInteger, v: BuiltinValue
):
    """``insertCoin`` (Builtins.hs:2444-2456, Value.hs:382-421)."""
    return BuiltinValue(_value.insert_coin(c.value, t.value, q.value, v.entries))


@typechecked(BuiltinByteString, BuiltinByteString, BuiltinValue)
def _lookup_coin(c: BuiltinByteString, t: BuiltinByteString, v: BuiltinValue):
    """``lookupCoin`` (Builtins.hs:2457-2463, Value.hs:453-457)."""
    return BuiltinInteger(_value.lookup_coin(c.value, t.value, v.entries))


@typechecked(BuiltinValue, BuiltinValue)
def _union_value(a: BuiltinValue, b: BuiltinValue):
    """``unionValue`` (Builtins.hs:2464-2470, Value.hs:553-583)."""
    return BuiltinValue(_value.union_value(a.entries, b.entries))


@typechecked(BuiltinValue, BuiltinValue)
def _value_contains(a: BuiltinValue, b: BuiltinValue):
    """``valueContains`` (Builtins.hs:2471-2478, Value.hs:532-543)."""
    return BuiltinBool(_value.value_contains(a.entries, b.entries))


@typechecked(BuiltinValue)
def _value_data(v: BuiltinValue):
    """``valueData`` (Builtins.hs:2479-2485, Value.hs:585-598).

    ``Map [(B currency, Map [(B token, I quantity)])]`` in ascending order;
    fails above ``valueDataMaxSize`` entries.
    """
    if _value.total_size(v.entries) > _value.VALUE_DATA_MAX_SIZE:
        raise BuiltinEvaluationFailure(
            f"valueData: maximum input size ({_value.VALUE_DATA_MAX_SIZE}) exceeded"
        )
    return PlutusMap(
        tuple(
            (
                PlutusByteString(c),
                PlutusMap(
                    tuple((PlutusByteString(t), PlutusInteger(q)) for t, q in tokens)
                ),
            )
            for c, tokens in v.entries
        )
    )


@typechecked(PlutusData)
def _un_value_data(d: PlutusData):
    """``unValueData`` (Builtins.hs:2486-2492, Value.hs:602-632).

    The ``Data`` must be ``Map [(B currency, Map [(B token, I quantity)])]``
    with keys of at most 32 bytes and 128-bit quantities, then
    ``buildValueWith``: strictly ascending keys, no empty inner map, no zero.
    """

    def un_map(x):
        if not isinstance(x, PlutusMap):
            raise BuiltinEvaluationFailure("unValueData: non-Map constructor")
        return list(x.value)

    def un_b(x):
        if not isinstance(x, PlutusByteString):
            raise BuiltinEvaluationFailure("unValueData: non-B constructor")
        if not _value.is_key(x.value):
            raise BuiltinEvaluationFailure(f"unValueData: invalid key: {list(x.value)}")
        return x.value

    def un_q(x):
        if not isinstance(x, PlutusInteger):
            raise BuiltinEvaluationFailure("unValueData: non-I constructor")
        if not _value.is_quantity(x.value):
            raise BuiltinEvaluationFailure("unValueData: invalid quantity")
        return x.value

    outer = [
        (un_b(c), [(un_b(t), un_q(q)) for t, q in un_map(tokens)])
        for c, tokens in un_map(d)
    ]
    try:
        return BuiltinValue(_value.build_value_with("unValueData", outer).entries)
    except _value.ValueBuildError as e:
        raise BuiltinEvaluationFailure(str(e)) from None


@typechecked(BuiltinInteger, BuiltinValue)
def _scale_value(c: BuiltinInteger, v: BuiltinValue):
    """``scaleValue`` (Builtins.hs:2493-2499, Value.hs:649-674)."""
    return BuiltinValue(_value.scale_value(c.value, v.entries))


# --- Builtin batch 7 (flat tags 101-105) ---------------------------------------------
#
# No protocol version enables these yet (``futurePV`` in Versions.hs); the
# machine still evaluates them, as Haskell's ``uplc`` does.

#: ``maximumIndexCount`` (PlutusCore/Arrays.hs:34-36).
_MULTI_INDEX_MAXIMUM_INDEX_COUNT = 1024
#: ``policyFilterMaxSize`` (PlutusCore/Value.hs:466-469).
_POLICY_FILTER_MAX_SIZE = 8191


def _list_of(xs: AST, typ, name: str) -> list:
    """Unlift a list constant whose element type is ``typ`` (fails on any other list type)."""
    if not isinstance(xs, BuiltinList) or not isinstance(xs.sample_value, typ):
        raise BuiltinTypeError(f"{name}: expected a list of {typ.__name__}")
    return list(xs.values)


def _multi_index_array(xs: BuiltinArray, ixs: BuiltinList):
    """``multiIndexArray`` (Builtins.hs:2500-2516, Arrays.hs:48-69).

    The elements at the given indices, in order; at most 1024 indices, each in range.
    """
    if not isinstance(xs, BuiltinArray):
        raise BuiltinTypeError("multiIndexArray: expected an array")
    indices = _list_of(ixs, BuiltinInteger, "multiIndexArray")
    if len(indices) > _MULTI_INDEX_MAXIMUM_INDEX_COUNT:
        raise BuiltinEvaluationFailure(
            "multiIndexArray: too many indices (maximum is 1024)"
        )
    out = []
    n = len(xs.values)
    for i in indices:
        if not 0 <= i.value < n:
            raise BuiltinEvaluationFailure("multiIndexArray: array index out of bounds")
        out.append(xs.values[i.value])
    return BuiltinList(out, xs.sample_value)


@typechecked(BuiltinValue)
def _policies(v: BuiltinValue):
    """``policies`` (Builtins.hs:2517-2523, Value.hs:462-464): the currency symbols, ascending."""
    return BuiltinList(
        [BuiltinByteString(c) for c, _ in v.entries], BuiltinByteString(b"")
    )


@typechecked(BuiltinValue)
def _asset_count(v: BuiltinValue):
    """``assetCount`` (Builtins.hs:2524-2530): ``Value.totalSize``, the number of entries."""
    return BuiltinInteger(sum(len(tokens) for _, tokens in v.entries))


def _policy_filter(keep: bool, name: str):
    """``keepPolicies``/``dropPolicies`` (Builtins.hs:2531-2544, Value.hs:481-503).

    Ids longer than 32 bytes are skipped (``mapMaybe k``); a Value with more than
    8191 currencies fails.
    """

    def run(ps: BuiltinList, v: BuiltinValue):
        policies = _list_of(ps, BuiltinByteString, name)
        if not isinstance(v, BuiltinValue):
            raise BuiltinTypeError(f"{name}: expected a value")
        if len(v.entries) > _POLICY_FILTER_MAX_SIZE:
            raise BuiltinEvaluationFailure(
                f"{name}: maximum number of policies ({_POLICY_FILTER_MAX_SIZE}) exceeded"
            )
        wanted = {p.value for p in policies if _value.is_key(p.value)}
        return BuiltinValue(
            tuple((c, t) for c, t in v.entries if (c in wanted) == keep)
        )

    return run


two_ints = typechecked(BuiltinInteger, BuiltinInteger)
two_bytestrings = typechecked(BuiltinByteString, BuiltinByteString)
two_strings = typechecked(BuiltinString, BuiltinString)
single_bytestring = typechecked(BuiltinByteString)
single_data = typechecked(PlutusData)
single_data_int = typechecked(PlutusInteger)
single_data_bytes = typechecked(PlutusByteString)
single_data_list = typechecked(PlutusList)
single_data_map = typechecked(PlutusMap)
single_data_constr = typechecked(PlutusConstr)

BuiltInFunEvalMap = {
    BuiltInFun.AddInteger: two_ints(lambda x, y: x + y),
    BuiltInFun.SubtractInteger: two_ints(lambda x, y: x - y),
    BuiltInFun.MultiplyInteger: two_ints(lambda x, y: x * y),
    # round towards -inf
    BuiltInFun.DivideInteger: two_ints(lambda x, y: x // y),
    # round towards 0
    BuiltInFun.QuotientInteger: two_ints(_quot),
    # (x `quot` y)*y + (x `rem` y) == x
    BuiltInFun.RemainderInteger: two_ints(lambda x, y: x - _quot(x, y) * y),
    # (x `div` y)*y + (x `mod` y) == x
    BuiltInFun.ModInteger: two_ints(lambda x, y: x % y),
    BuiltInFun.EqualsInteger: two_ints(lambda x, y: x == y),
    BuiltInFun.LessThanInteger: two_ints(lambda x, y: x < y),
    BuiltInFun.LessThanEqualsInteger: two_ints(lambda x, y: x <= y),
    BuiltInFun.AppendByteString: two_bytestrings(lambda x, y: x + y),
    BuiltInFun.ConsByteString: typechecked(BuiltinInteger, BuiltinByteString)(
        lambda x, y: BuiltinByteString(bytes([x.value])) + y
    ),
    BuiltInFun.SliceByteString: typechecked(
        BuiltinInteger, BuiltinInteger, BuiltinByteString
    )(lambda x, y, z: BuiltinByteString(z.value[max(x.value, 0) :][: max(y.value, 0)])),
    BuiltInFun.LengthOfByteString: single_bytestring(
        lambda x: BuiltinInteger(len(x.value))
    ),
    BuiltInFun.IndexByteString: typechecked(BuiltinByteString, BuiltinInteger)(
        lambda x, y: x[y]
    ),
    BuiltInFun.EqualsByteString: two_bytestrings(lambda x, y: x == y),
    BuiltInFun.LessThanByteString: two_bytestrings(lambda x, y: x < y),
    BuiltInFun.LessThanEqualsByteString: two_bytestrings(lambda x, y: x <= y),
    BuiltInFun.Sha2_256: single_bytestring(
        lambda x: BuiltinByteString(hashlib.sha256(x.value).digest())
    ),
    BuiltInFun.Sha3_256: single_bytestring(
        lambda x: BuiltinByteString(hashlib.sha3_256(x.value).digest())
    ),
    BuiltInFun.Blake2b_256: single_bytestring(
        lambda x: BuiltinByteString(hashlib.blake2b(x.value, digest_size=32).digest())
    ),
    # BuiltInFun.VerifySignature: verify_ed25519,
    BuiltInFun.VerifyEd25519Signature: verify_ed25519,
    BuiltInFun.VerifyEcdsaSecp256k1Signature: verify_ecdsa_secp256k1,
    BuiltInFun.VerifySchnorrSecp256k1Signature: verify_schnorr_secp256k1,
    BuiltInFun.AppendString: two_strings(lambda x, y: x + y),
    BuiltInFun.EqualsString: two_strings(lambda x, y: x == y),
    BuiltInFun.EncodeUtf8: typechecked(BuiltinString)(
        lambda x: BuiltinByteString(x.value.encode("utf8"))
    ),
    BuiltInFun.DecodeUtf8: single_bytestring(
        lambda x: BuiltinString(x.value.decode("utf8"))
    ),
    BuiltInFun.IfThenElse: _IfThenElse,
    BuiltInFun.ChooseUnit: typechecked(BuiltinUnit, AST)(lambda x, y: y),
    BuiltInFun.Trace: typechecked(BuiltinString, AST)(lambda x, y: y),
    BuiltInFun.FstPair: typechecked(BuiltinPair)(lambda x: x[0]),
    BuiltInFun.SndPair: typechecked(BuiltinPair)(lambda x: x[1]),
    BuiltInFun.ChooseList: typechecked(BuiltinList, AST, AST)(
        lambda l, x, y: x if BuiltinList([], l.sample_value) == l else y
    ),
    BuiltInFun.MkCons: _MkCons,
    BuiltInFun.HeadList: typechecked(BuiltinList)(lambda l: l[0]),
    BuiltInFun.TailList: _TailList,
    BuiltInFun.NullList: typechecked(BuiltinList)(
        lambda l: BuiltinBool(l.values == [])
    ),
    BuiltInFun.ChooseData: _ChooseData,
    # constrDataD :: Integer/Word64 -> [Data] -> Data (Builtins.hs:1763-1777)
    BuiltInFun.ConstrData: typechecked(BuiltinInteger, BuiltinList)(
        lambda x, y: PlutusConstr(x.value, _data_list(y, "constrData"))
    ),
    BuiltInFun.MapData: _MapData,
    BuiltInFun.ListData: typechecked(BuiltinList)(
        lambda x: PlutusList(_data_list(x, "listData"))
    ),
    BuiltInFun.IData: typechecked(BuiltinInteger)(lambda x: PlutusInteger(x.value)),
    BuiltInFun.BData: single_bytestring(lambda x: PlutusByteString(x.value)),
    BuiltInFun.UnConstrData: single_data_constr(
        lambda x: BuiltinPair(
            BuiltinInteger(x.constructor), BuiltinList(x.fields, PlutusData())
        )
    ),
    BuiltInFun.UnMapData: single_data_map(
        lambda x: BuiltinList(
            [BuiltinPair(k, v) for k, v in x.items()],
            BuiltinPair(PlutusData(), PlutusData()),
        )
    ),
    BuiltInFun.UnListData: single_data_list(
        lambda x: BuiltinList(x.value, PlutusData())
    ),
    BuiltInFun.UnIData: single_data_int(lambda x: BuiltinInteger(x.value)),
    BuiltInFun.UnBData: single_data_bytes(lambda x: BuiltinByteString(x.value)),
    BuiltInFun.EqualsData: typechecked(PlutusData, PlutusData)(
        lambda x, y: BuiltinBool(x == y)
    ),
    # mkPairDataDenotation :: Data -> Data -> (Data, Data) (Builtins.hs:1876-1882)
    BuiltInFun.MkPairData: typechecked(PlutusData, PlutusData)(
        lambda x, y: BuiltinPair(x, y)
    ),
    # mkNilDataDenotation :: () -> [Data] (Builtins.hs:1883-1902): the argument
    # must be the unit constant.
    BuiltInFun.MkNilData: typechecked(BuiltinUnit)(
        lambda _: BuiltinList([], PlutusData())
    ),
    BuiltInFun.MkNilPairData: typechecked(BuiltinUnit)(
        lambda _: BuiltinList([], BuiltinPair(PlutusData(), PlutusData()))
    ),
    BuiltInFun.SerialiseData: single_data(
        lambda x: BuiltinByteString(plutus_cbor_dumps(x))
    ),
    BuiltInFun.Keccak_256: single_bytestring(
        lambda x: BuiltinByteString(
            keccak.new(digest_bits=256).update(x.value).digest()
        )
    ),
    BuiltInFun.Blake2b_224: single_bytestring(
        lambda x: BuiltinByteString(hashlib.blake2b(x.value, digest_size=28).digest())
    ),
    BuiltInFun.IntegerToByteString: typechecked(
        BuiltinBool, BuiltinInteger, BuiltinInteger
    )(_int_to_bytestring_endianness),
    BuiltInFun.ByteStringToInteger: typechecked(BuiltinBool, BuiltinByteString)(
        _bytestring_to_int_endianness
    ),
    BuiltInFun.AndByteString: typechecked(
        BuiltinBool, BuiltinByteString, BuiltinByteString
    )(_map_bytes_trunc(lambda x, y: x & y, 255)),
    BuiltInFun.OrByteString: typechecked(
        BuiltinBool, BuiltinByteString, BuiltinByteString
    )(_map_bytes_trunc(lambda x, y: x | y, 0)),
    BuiltInFun.XorByteString: typechecked(
        BuiltinBool, BuiltinByteString, BuiltinByteString
    )(_map_bytes_trunc(lambda x, y: x ^ y, 0)),
    BuiltInFun.ComplementByteString: typechecked(BuiltinByteString)(
        lambda xs: BuiltinByteString(bytes(~x % 256 for x in xs.value))
    ),
    BuiltInFun.ShiftByteString: typechecked(BuiltinByteString, BuiltinInteger)(
        _shift_bytes
    ),
    BuiltInFun.RotateByteString: typechecked(BuiltinByteString, BuiltinInteger)(
        _rotate_bytes
    ),
    BuiltInFun.CountSetBits: typechecked(BuiltinByteString)(_count_set_bits),
    BuiltInFun.FindFirstSetBit: typechecked(BuiltinByteString)(_find_first_set_bit),
    BuiltInFun.ReadBit: typechecked(BuiltinByteString, BuiltinInteger)(_read_bit),
    BuiltInFun.WriteBits: typechecked(BuiltinByteString, BuiltinList, BuiltinBool)(
        _write_bits
    ),
    BuiltInFun.ReplicateByte: typechecked(BuiltinInteger, BuiltinInteger)(
        _replicate_bytes
    ),
    BuiltInFun.Ripemd_160: typechecked(BuiltinByteString)(
        lambda x: BuiltinByteString(RIPEMD160Hash(x.value).digest())
    ),
    BuiltInFun.Bls12_381_G1_Uncompress: _bls_uncompress(
        BuiltinBLS12381G1Element,
        BlstP1Element,
        48,
        "bls12_381_G1_uncompress",
    ),
    BuiltInFun.Bls12_381_G1_Compress: typechecked(BuiltinBLS12381G1Element)(
        lambda x: BuiltinByteString(x.value.compress())
    ),
    BuiltInFun.Bls12_381_G1_Add: typechecked(
        BuiltinBLS12381G1Element, BuiltinBLS12381G1Element
    )(lambda x, y: BuiltinBLS12381G1Element(x.value + y.value)),
    BuiltInFun.Bls12_381_G1_Neg: typechecked(BuiltinBLS12381G1Element)(
        lambda x: BuiltinBLS12381G1Element(-x.value)
    ),
    BuiltInFun.Bls12_381_G1_ScalarMul: typechecked(
        BuiltinInteger, BuiltinBLS12381G1Element
    )(lambda x, y: BuiltinBLS12381G1Element(y.value.scalar_mul(x.value))),
    BuiltInFun.Bls12_381_G1_HashToGroup: _bls_hash_to_group(
        BuiltinBLS12381G1Element,
        BlstP1Element,
        "bls12_381_G1_hashToGroup",
    ),
    BuiltInFun.Bls12_381_G1_Equal: typechecked(
        BuiltinBLS12381G1Element, BuiltinBLS12381G1Element
    )(
        lambda x, y: BuiltinBool(x.value == y.value),
    ),
    BuiltInFun.Bls12_381_G2_Uncompress: _bls_uncompress(
        BuiltinBLS12381G2Element,
        BlstP2Element,
        96,
        "bls12_381_G2_uncompress",
    ),
    BuiltInFun.Bls12_381_G2_Compress: typechecked(BuiltinBLS12381G2Element)(
        lambda x: BuiltinByteString(x.value.compress())
    ),
    BuiltInFun.Bls12_381_G2_Add: typechecked(
        BuiltinBLS12381G2Element, BuiltinBLS12381G2Element
    )(lambda x, y: BuiltinBLS12381G2Element(x.value + y.value)),
    BuiltInFun.Bls12_381_G2_Neg: typechecked(BuiltinBLS12381G2Element)(
        lambda x: BuiltinBLS12381G2Element(-x.value)
    ),
    BuiltInFun.Bls12_381_G2_ScalarMul: typechecked(
        BuiltinInteger, BuiltinBLS12381G2Element
    )(lambda x, y: BuiltinBLS12381G2Element(y.value.scalar_mul(x.value))),
    BuiltInFun.Bls12_381_G2_HashToGroup: _bls_hash_to_group(
        BuiltinBLS12381G2Element,
        BlstP2Element,
        "bls12_381_G2_hashToGroup",
    ),
    BuiltInFun.Bls12_381_G2_Equal: typechecked(
        BuiltinBLS12381G2Element, BuiltinBLS12381G2Element
    )(
        lambda x, y: BuiltinBool(x.value == y.value),
    ),
    BuiltInFun.Bls12_381_MillerLoop: typechecked(
        BuiltinBLS12381G1Element, BuiltinBLS12381G2Element
    )(
        lambda x, y: BuiltinBLS12381Mlresult(
            _crypto.pyblst.miller_loop(x.value, y.value)
        )
    ),
    BuiltInFun.Bls12_381_MulMlResult: typechecked(
        BuiltinBLS12381Mlresult, BuiltinBLS12381Mlresult
    )(lambda x, y: BuiltinBLS12381Mlresult(x.value * y.value)),
    BuiltInFun.Bls12_381_FinalVerify: typechecked(
        BuiltinBLS12381Mlresult, BuiltinBLS12381Mlresult
    )(lambda x, y: BuiltinBool(_crypto.pyblst.final_verify(x.value, y.value))),
    # Batch 6 (flat tags 87-100).
    BuiltInFun.ExpModInteger: _exp_mod_integer,
    BuiltInFun.DropList: _drop_list,
    BuiltInFun.LengthOfArray: _length_of_array,
    BuiltInFun.ListToArray: _list_to_array,
    BuiltInFun.IndexArray: _index_array,
    BuiltInFun.Bls12_381_G1_MultiScalarMul: _multi_scalar_mul(
        BuiltinBLS12381G1Element,
        lambda: _crypto.pyblst.BlstP1Element(),
        "G1.multiScalarMul",
    ),
    BuiltInFun.Bls12_381_G2_MultiScalarMul: _multi_scalar_mul(
        BuiltinBLS12381G2Element,
        lambda: _crypto.pyblst.BlstP2Element(),
        "G2.multiScalarMul",
    ),
    BuiltInFun.InsertCoin: _insert_coin,
    BuiltInFun.LookupCoin: _lookup_coin,
    BuiltInFun.UnionValue: _union_value,
    BuiltInFun.ValueContains: _value_contains,
    BuiltInFun.ValueData: _value_data,
    BuiltInFun.UnValueData: _un_value_data,
    BuiltInFun.ScaleValue: _scale_value,
    # Batch 7 (flat tags 101-105).
    BuiltInFun.MultiIndexArray: _multi_index_array,
    BuiltInFun.Policies: _policies,
    BuiltInFun.AssetCount: _asset_count,
    BuiltInFun.KeepPolicies: _policy_filter(True, "keepPolicies"),
    BuiltInFun.DropPolicies: _policy_filter(False, "dropPolicies"),
}

BuiltInFunForceMap = defaultdict(int)
BuiltInFunForceMap.update(
    {
        BuiltInFun.IfThenElse: 1,
        BuiltInFun.ChooseUnit: 1,
        BuiltInFun.Trace: 1,
        BuiltInFun.FstPair: 2,
        BuiltInFun.SndPair: 2,
        BuiltInFun.ChooseList: 2,
        BuiltInFun.MkCons: 1,
        BuiltInFun.HeadList: 1,
        BuiltInFun.TailList: 1,
        BuiltInFun.NullList: 1,
        BuiltInFun.ChooseData: 1,
        BuiltInFun.DropList: 1,
        BuiltInFun.LengthOfArray: 1,
        BuiltInFun.ListToArray: 1,
        BuiltInFun.IndexArray: 1,
        BuiltInFun.MultiIndexArray: 1,
    }
)


def _dumps_term(term: "AST", dialect=UPLCDialect.Plutus) -> str:
    """The textual form of a term, without recursion.

    Every term node's ``dumps`` goes through here, so results of any depth
    print (the readback of evaluation results). A closure that still carries
    a captured state is discharged first.
    """
    parts: List[str] = []
    stack: list = [term]
    while stack:
        t = stack.pop()
        if type(t) is str:
            parts.append(t)
        elif isinstance(t, Constant):
            parts.append(t.dumps(dialect=dialect))
        elif isinstance(t, Variable):
            parts.append(str(t.name))
        elif isinstance(t, (BoundStateLambda, BoundStateDelay)):
            if t.state:
                stack.append(t.discharge())
            elif isinstance(t, BoundStateLambda):
                parts.append(f"(lam {t.var_name} ")
                stack.append(")")
                stack.append(t.term)
            else:
                parts.append("(delay ")
                stack.append(")")
                stack.append(t.term)
        elif isinstance(t, Apply):
            parts.append("[")
            stack.append("]")
            stack.append(t.x)
            stack.append(" ")
            stack.append(t.f)
        elif isinstance(t, Force):
            parts.append("(force ")
            stack.append(")")
            stack.append(t.term)
        elif isinstance(t, ForcedBuiltIn):
            args = t.bound_arguments
            for _ in args:
                parts.append("[")
            parts.append("(force " * t.applied_forces)
            parts.append(f"(builtin {t.builtin.name[0].lower()}{t.builtin.name[1:]})")
            parts.append(")" * t.applied_forces)
            for a in reversed(args):
                stack.append("]")
                stack.append(a)
                stack.append(" ")
        elif isinstance(t, Error):
            parts.append("(error)")
        elif isinstance(t, Constr):
            parts.append(f"(constr {t.tag} ")
            stack.append(")")
            for i in range(len(t.fields) - 1, -1, -1):
                stack.append(t.fields[i])
                if i:
                    stack.append(" ")
        elif isinstance(t, Case):
            parts.append("(case ")
            stack.append(")")
            if not t.branches:
                stack.append(" ")
            for b in reversed(t.branches):
                stack.append(b)
                stack.append(" ")
            stack.append(t.scrutinee)
        elif isinstance(t, Program):
            parts.append(f"(program {'.'.join(str(x) for x in t.version)} ")
            stack.append(")")
            stack.append(t.term)
        else:
            parts.append(t.dumps(dialect=dialect))
    return "".join(parts)


@dataclass
class Program(AST):
    version: typing.Tuple[int, int, int]
    term: AST
    _fields = ["term"]

    def eval(self, context, state):
        return self.term.eval(context, state)

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)


@dataclass
class Variable(AST):
    name: str

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return self.name


@dataclass
class BoundStateLambda(AST):
    var_name: str
    term: AST
    state: frozendict.frozendict
    _fields = ["term"]

    def discharge(self) -> "Lambda":
        """Substitute the captured state into the body, producing a plain Lambda.

        Haskell: ``dischargeCekValue`` (Cek/Internal.hs:654-698); iterative,
        see :func:`uplc.machine.discharge_ast`.
        """
        from .machine import discharge_ast

        return discharge_ast(self)

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)

    def ex_mem(self) -> int:
        return 1


@dataclass
class Lambda(BoundStateLambda):
    var_name: str
    term: AST
    state: frozendict.frozendict = dataclasses.field(
        default_factory=frozendict.frozendict
    )


@dataclass
class BoundStateDelay(AST):
    term: AST
    state: frozendict.frozendict
    _fields = ["term"]

    def discharge(self) -> "Delay":
        """Substitute the captured state into the body, producing a plain Delay."""
        from .machine import discharge_ast

        return discharge_ast(self)

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)

    def ex_mem(self) -> int:
        return 1


@dataclass
class Delay(BoundStateDelay):
    term: AST
    state: frozendict.frozendict = dataclasses.field(
        default_factory=frozendict.frozendict
    )


@dataclass
class Force(AST):
    term: AST
    _fields = ["term"]

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)


@dataclass
class ForcedBuiltIn(AST):
    builtin: BuiltInFun
    applied_forces: int
    bound_arguments: List[AST]

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)

    def ex_mem(self) -> int:
        return 1


@dataclass
class BuiltIn(ForcedBuiltIn):
    builtin: BuiltInFun
    applied_forces: int = dataclasses.field(default=0)
    bound_arguments: list = dataclasses.field(default_factory=lambda: [])


@dataclass
class Error(AST):
    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return f"(error)"


@dataclass
class Apply(AST):
    f: AST
    x: AST
    _fields = ["f", "x"]

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)


@dataclass
class Constr(AST):
    tag: int
    fields: List[AST]

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)

    def ex_mem(self) -> int:
        # A ``VConstr`` value measures 1 (instance ExMemoryUsage (CekValue uni fun ann),
        # UntypedPlutusCore/Evaluation/Machine/Cek/Internal.hs:751-759).
        return 1

    @property
    def _fields(self):
        return [f"fields_{i}" for i in range(len(self.fields))]

    def __getattr__(self, item):
        try:
            if item.startswith("fields_"):
                index = int(item.split("_")[1])
                return self.fields[index]
        except:
            pass
        return object.__getattribute__(self, item)

    def __setattr__(self, key, value):
        try:
            if key.startswith("fields_"):
                index = int(key.split("_")[1])
                newlist = self.fields.copy()
                newlist[index] = value
                self.fields = newlist
        except:
            pass
        return object.__setattr__(self, key, value)


@dataclass
class Case(AST):
    scrutinee: AST
    branches: List[AST]

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return _dumps_term(self, dialect)

    @property
    def _fields(self):
        return ["scrutinee"] + [f"branches_{i}" for i in range(len(self.branches))]

    def __getattr__(self, item):
        try:
            if item.startswith("branches_"):
                index = int(item.split("_")[1])
                return self.branches[index]
        except:
            pass
        return super().__getattribute__(item)

    def __setattr__(self, key, value):
        try:
            if key.startswith("branches_"):
                index = int(key.split("_")[1])
                newlist = self.branches.copy()
                newlist[index] = value
                self.branches = newlist
        except:
            pass
        return object.__setattr__(self, key, value)


# The Data codec works on the classes above; imported last to break the cycle.
# Plutus Data CBOR, equality, hashing and memory usage live in data_codec
# (ported from SteelSwap/vibe-node #182, data.py@d537438; MIT, see NOTICE.md).
from . import data_codec as _data_codec  # noqa: E402
