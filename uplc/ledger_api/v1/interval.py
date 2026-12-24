"""``PlutusLedgerApi.V1.Interval``: the types and their ``ToData``/``FromData``.

plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Interval.hs``. The
interval algebra (``member``, ``hull``, ...) is not ported; the ledger only
builds intervals and scripts only see their ``Data``.

``Data`` shapes (Interval.hs:460-463):

* ``Extended a``: ``NegInf`` = ``Constr 0 []``, ``Finite a`` = ``Constr 1 [a]``,
  ``PosInf`` = ``Constr 2 []``;
* ``UpperBound a`` / ``LowerBound a``: ``Constr 0 [extended, closure]``, the
  closure a ``Bool`` (``type Closure = Bool``, Interval.hs:137);
* ``Interval a``: ``Constr 0 [ivFrom, ivTo]``.

The element type is a parameter: ``from_data`` takes the element's class
(for example :class:`~uplc.ledger_api.v1.time.POSIXTime`), and ``to_data``
calls the element's own ``to_data``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Generic, Optional, Type, TypeVar

from ...ast import PlutusData
from ..is_data import (
    IsData,
    NoParse,
    bool_from_data,
    bool_to_data,
    constr_fields,
    constr_index,
    constr_to_data,
    parse,
)

__all__ = [
    "Closure",
    "Extended",
    "Finite",
    "Interval",
    "LowerBound",
    "NegInf",
    "PosInf",
    "UpperBound",
]

A = TypeVar("A")
_Dec = Callable[[PlutusData], Any]

#: ``type Closure = Bool`` (Interval.hs:137): ``True`` is inclusive.
Closure = bool


class Extended(IsData, Generic[A]):
    """``data Extended a = NegInf | Finite a | PosInf`` (Interval.hs:117)."""

    __slots__ = ()
    HASKELL_TYPE = "Extended"

    @classmethod
    def _from_data(cls, d: PlutusData, dec_a: _Dec) -> "Extended[Any]":  # type: ignore[override]
        i = constr_index(d)
        if i == NegInf.CONSTR_INDEX:
            constr_fields(d, i, 0)
            return NegInf()
        if i == Finite.CONSTR_INDEX:
            (a,) = constr_fields(d, i, 1)
            return Finite(dec_a(a))
        if i == PosInf.CONSTR_INDEX:
            constr_fields(d, i, 0)
            return PosInf()
        raise NoParse

    @classmethod
    def from_data(cls, d: PlutusData, element: Type[IsData]) -> "Optional[Extended[Any]]":  # type: ignore[override]
        return parse(lambda x: Extended._from_data(x, element._from_data), d)


@dataclass(frozen=True)
class NegInf(Extended[A]):
    """``NegInf``: ``Constr 0 []`` (Interval.hs:460)."""

    CONSTR_INDEX = 0
    HASKELL_CONSTRUCTOR = "NegInf"

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [])


@dataclass(frozen=True)
class Finite(Extended[A]):
    """``Finite a``: ``Constr 1 [a]`` (Interval.hs:460)."""

    value: A
    CONSTR_INDEX = 1
    HASKELL_CONSTRUCTOR = "Finite"

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.value.to_data()])  # type: ignore[attr-defined]


@dataclass(frozen=True)
class PosInf(Extended[A]):
    """``PosInf``: ``Constr 2 []`` (Interval.hs:460)."""

    CONSTR_INDEX = 2
    HASKELL_CONSTRUCTOR = "PosInf"

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [])


@dataclass(frozen=True)
class UpperBound(IsData, Generic[A]):
    """``data UpperBound a = UpperBound (Extended a) Closure`` (Interval.hs:140).

    ``makeIsDataIndexed ''UpperBound [('UpperBound, 0)]`` (Interval.hs:461).
    Haskell's fields are positional; here they are ``extended`` and ``closure``.
    """

    extended: Extended[A]
    closure: Closure
    HASKELL_TYPE = "UpperBound"
    HASKELL_CONSTRUCTOR = "UpperBound"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX, [self.extended.to_data(), bool_to_data(self.closure)]
        )

    @classmethod
    def _from_data(cls, d: PlutusData, dec_a: _Dec) -> "UpperBound[Any]":  # type: ignore[override]
        e, c = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(Extended._from_data(e, dec_a), bool_from_data(c))

    @classmethod
    def from_data(cls, d: PlutusData, element: Type[IsData]) -> "Optional[UpperBound[Any]]":  # type: ignore[override]
        return parse(lambda x: cls._from_data(x, element._from_data), d)


@dataclass(frozen=True)
class LowerBound(IsData, Generic[A]):
    """``data LowerBound a = LowerBound (Extended a) Closure`` (Interval.hs:192).

    ``makeIsDataIndexed ''LowerBound [('LowerBound, 0)]`` (Interval.hs:462).
    """

    extended: Extended[A]
    closure: Closure
    HASKELL_TYPE = "LowerBound"
    HASKELL_CONSTRUCTOR = "LowerBound"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX, [self.extended.to_data(), bool_to_data(self.closure)]
        )

    @classmethod
    def _from_data(cls, d: PlutusData, dec_a: _Dec) -> "LowerBound[Any]":  # type: ignore[override]
        e, c = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(Extended._from_data(e, dec_a), bool_from_data(c))

    @classmethod
    def from_data(cls, d: PlutusData, element: Type[IsData]) -> "Optional[LowerBound[Any]]":  # type: ignore[override]
        return parse(lambda x: cls._from_data(x, element._from_data), d)


@dataclass(frozen=True)
class Interval(IsData, Generic[A]):
    """``data Interval a = Interval {ivFrom :: LowerBound a, ivTo :: UpperBound a}`` (Interval.hs:82).

    ``makeIsDataIndexed ''Interval [('Interval, 0)]`` (Interval.hs:463).
    """

    iv_from: LowerBound[A]
    iv_to: UpperBound[A]
    HASKELL_TYPE = "Interval"
    HASKELL_CONSTRUCTOR = "Interval"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX, [self.iv_from.to_data(), self.iv_to.to_data()]
        )

    @classmethod
    def _from_data(cls, d: PlutusData, dec_a: _Dec) -> "Interval[Any]":  # type: ignore[override]
        lo, hi = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(LowerBound._from_data(lo, dec_a), UpperBound._from_data(hi, dec_a))

    @classmethod
    def from_data(cls, d: PlutusData, element: Type[IsData]) -> "Optional[Interval[Any]]":  # type: ignore[override]
        return parse(lambda x: cls._from_data(x, element._from_data), d)
