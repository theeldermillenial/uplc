"""``ToData`` and ``FromData`` for the plutus-ledger-api types, on uplc's ``Data``.

Port of the parts of plutus-tx 1.71.0.0 that the ledger-API types' ``ToData``
and ``FromData`` instances are built from (paths relative to
``plutus-tx/src/PlutusTx/`` at tag ``1.71.0.0``, commit ``261766ad``):

| Python | Haskell |
|---|---|
| :func:`integer_to_data` / :func:`integer_from_data` | ``instance ToData Integer`` / ``FromData Integer`` (IsData/Class.hs:89, 92) |
| :func:`bytes_to_data` / :func:`bytes_from_data` | ``instance ToData BuiltinByteString`` / ``FromData`` (IsData/Class.hs:100, 103) |
| :func:`list_to_data` / :func:`list_from_data` | ``instance ToData [a]`` / ``FromData [a]`` (IsData/Class.hs:111, 122) |
| :func:`bool_to_data` / :func:`bool_from_data` | ``makeIsDataSchemaIndexed ''Bool [('False, 0), ('True, 1)]`` (IsData/Instances.hs:23) |
| :func:`maybe_to_data` / :func:`maybe_from_data` | ``makeIsDataSchemaIndexed ''Maybe [('Just, 0), ('Nothing, 1)]`` (IsData/Instances.hs:24) |
| :func:`pair_to_data` / :func:`pair_from_data` | ``unstableMakeIsDataSchema ''(,)`` (IsData/Instances.hs:30), constructor 0 |
| :func:`constr_to_data` | ``toDataClause`` / ``mkConstrCreateExpr`` (IsData/TH.hs:143, 47) |
| :func:`constr_fields` | ``fromDataClause`` / ``mkConstrPartsMatchPattern`` (IsData/TH.hs:173, 51) |

``FromData`` returns ``Maybe a`` and never throws. Here the per-type decoders
(``_from_data``) raise :class:`NoParse`, and every public ``from_data`` turns
that into ``None``, so a caller sees ``Maybe`` and a malformed ``Data`` never
raises anything else (``ContextDecoding.hs``: "these should return Nothing and
not throw").

The constructor match is Haskell's, including where it is lenient: for a
constructor with ``n`` fields, ``mkConstrPartsMatchPattern`` reads the first
``n`` elements with ``headMaybe``/``uncons`` and ignores the rest, so a
``Constr i`` with **more** than ``n`` fields still parses (the extra fields
are dropped), and a constructor with no fields accepts any field list. Only a
wrong index, too few fields or a field that does not parse give ``Nothing``.
``UnsafeFromData`` is not ported.
"""

from __future__ import annotations

from typing import Any, Callable, ClassVar, Optional, Sequence, Tuple, TypeVar

from ..ast import (
    PlutusByteString,
    PlutusConstr,
    PlutusData,
    PlutusInteger,
    PlutusList,
)

__all__ = [
    "IsData",
    "NoParse",
    "bool_from_data",
    "bool_to_data",
    "bytes_from_data",
    "bytes_to_data",
    "constr_fields",
    "constr_index",
    "constr_to_data",
    "integer_from_data",
    "integer_to_data",
    "list_from_data",
    "list_to_data",
    "maybe_from_data",
    "maybe_to_data",
    "pair_from_data",
    "pair_to_data",
    "parse",
]

A = TypeVar("A")
B = TypeVar("B")

#: A decoder: ``Data`` to a value, raising :class:`NoParse` where Haskell's
#: ``fromBuiltinData`` gives ``Nothing``.
Decoder = Callable[[PlutusData], Any]


class NoParse(Exception):
    """``fromBuiltinData`` gave ``Nothing``. Internal: public entry points return ``None``."""


class IsData:
    """Base of the ledger-API types: ``to_data`` is ``toBuiltinData``, ``from_data`` is ``fromBuiltinData``.

    A subclass implements ``to_data`` and the classmethod ``_from_data``
    (raising :class:`NoParse`). For a sum type, ``_from_data`` lives on the
    base class (the Haskell type) and dispatches on the constructor index; the
    constructor classes carry ``HASKELL_TYPE``, ``HASKELL_CONSTRUCTOR`` and
    ``CONSTR_INDEX``, the index from the type's ``makeIsData*Indexed`` splice.
    """

    __slots__ = ()

    HASKELL_TYPE: ClassVar[str] = ""
    HASKELL_CONSTRUCTOR: ClassVar[str] = ""
    CONSTR_INDEX: ClassVar[int] = -1

    def to_data(self) -> PlutusData:
        raise NotImplementedError

    @classmethod
    def _from_data(cls, d: PlutusData) -> Any:
        raise NotImplementedError

    @classmethod
    def from_data(cls, d: PlutusData) -> Any:
        """``fromBuiltinData``: the value, or ``None`` for ``Nothing``. Never raises on ``Data``."""
        return parse(cls._from_data, d)


def parse(decoder: Callable[[PlutusData], A], d: object) -> Optional[A]:
    """Run ``decoder`` as ``fromBuiltinData``: the value, or ``None`` for ``Nothing``."""
    if not isinstance(d, PlutusData):
        raise TypeError(f"not a Plutus Data value: {type(d).__name__}")
    try:
        return decoder(d)
    except NoParse:
        return None


# --- primitives (IsData/Class.hs) -----------------------------------------------


def integer_to_data(i: int) -> PlutusData:
    """``toBuiltinData i = mkI i`` (IsData/Class.hs:89)."""
    return PlutusInteger(i)


def integer_from_data(d: PlutusData) -> int:
    """``matchData'`` accepting only ``I`` (IsData/Class.hs:92)."""
    if isinstance(d, PlutusInteger):
        return d.value
    raise NoParse


def bytes_to_data(b: bytes) -> PlutusData:
    """``toBuiltinData = mkB`` (IsData/Class.hs:100)."""
    return PlutusByteString(bytes(b))


def bytes_from_data(d: PlutusData) -> bytes:
    """``matchData'`` accepting only ``B`` (IsData/Class.hs:103)."""
    if isinstance(d, PlutusByteString):
        return d.value
    raise NoParse


def list_to_data(xs: Sequence[A], enc: Callable[[A], PlutusData]) -> PlutusData:
    """``toBuiltinData l = mkList (map toBuiltinData l)`` (IsData/Class.hs:111)."""
    return PlutusList([enc(x) for x in xs])


def list_from_data(d: PlutusData, dec: Callable[[PlutusData], A]) -> Tuple[A, ...]:
    """``matchData'`` accepting only ``List``, then every element (IsData/Class.hs:122)."""
    if not isinstance(d, PlutusList):
        raise NoParse
    return tuple(dec(x) for x in d.value)


# --- TH-derived instances (IsData/TH.hs, IsData/Instances.hs) --------------------


def constr_to_data(index: int, fields: Sequence[PlutusData]) -> PlutusData:
    """``mkConstr index [toBuiltinData f | f <- fields]`` (``mkConstrCreateExpr``, IsData/TH.hs:47)."""
    return PlutusConstr(index, list(fields))


def constr_fields(d: PlutusData, index: int, n: int) -> Tuple[PlutusData, ...]:
    """The first ``n`` fields of ``d`` if it is ``Constr index`` with at least ``n`` fields.

    ``mkConstrPartsMatchPattern`` (IsData/TH.hs:51): the index must be equal;
    ``n = 0`` matches any field list (pattern ``_``); otherwise the fields are
    taken with ``uncons``/``headMaybe``, so trailing extra fields are ignored.
    Anything else (not a ``Constr``, another index, fewer fields) is ``Nothing``.
    """
    if not isinstance(d, PlutusConstr) or d.constructor != index:
        raise NoParse
    fields = d.fields
    if len(fields) < n:
        raise NoParse
    return tuple(fields[:n])


def constr_index(d: PlutusData) -> int:
    """The constructor index of ``d``; ``Nothing`` if ``d`` is not a ``Constr`` (``matchData'``)."""
    if not isinstance(d, PlutusConstr):
        raise NoParse
    return d.constructor


def bool_to_data(b: bool) -> PlutusData:
    """``False`` is ``Constr 0 []``, ``True`` is ``Constr 1 []`` (IsData/Instances.hs:23)."""
    return PlutusConstr(1 if b else 0, [])


def bool_from_data(d: PlutusData) -> bool:
    """IsData/Instances.hs:23: ``Constr 0 _`` is ``False``, ``Constr 1 _`` is ``True``."""
    i = constr_index(d)
    if i == 0:
        return False
    if i == 1:
        return True
    raise NoParse


def maybe_to_data(x: Optional[A], enc: Callable[[A], PlutusData]) -> PlutusData:
    """``Just x`` is ``Constr 0 [x]``, ``Nothing`` is ``Constr 1 []`` (IsData/Instances.hs:24).

    Python ``None`` stands for ``Nothing``; no ledger-API type nests ``Maybe``.
    """
    if x is None:
        return PlutusConstr(1, [])
    return PlutusConstr(0, [enc(x)])


def maybe_from_data(d: PlutusData, dec: Callable[[PlutusData], A]) -> Optional[A]:
    """IsData/Instances.hs:24; ``None`` is a parsed ``Nothing`` (a failure raises :class:`NoParse`)."""
    i = constr_index(d)
    if i == 0:
        (x,) = constr_fields(d, 0, 1)
        return dec(x)
    if i == 1:
        return None
    raise NoParse


def pair_to_data(
    p: Tuple[A, B],
    enc_a: Callable[[A], PlutusData],
    enc_b: Callable[[B], PlutusData],
) -> PlutusData:
    """``(a, b)`` is ``Constr 0 [a, b]`` (``unstableMakeIsDataSchema ''(,)``, IsData/Instances.hs:30)."""
    a, b = p
    return PlutusConstr(0, [enc_a(a), enc_b(b)])


def pair_from_data(
    d: PlutusData,
    dec_a: Callable[[PlutusData], A],
    dec_b: Callable[[PlutusData], B],
) -> Tuple[A, B]:
    """IsData/Instances.hs:30: ``Constr 0`` with at least two fields."""
    a, b = constr_fields(d, 0, 2)
    return dec_a(a), dec_b(b)
