"""``PlutusTx.Ratio.Rational`` and its ``ToData``/``FromData``, as the V3 governance types use it.

Port of ``data Rational = Rational Integer Integer`` (plutus-tx 1.71.0.0,
commit ``261766ad``, ``plutus-tx/src/PlutusTx/Ratio.hs``:74) with its two
invariants (denominator positive, numerator and denominator coprime) and its
``Data`` instances (Ratio.hs:156-174):

* ``toBuiltinData (Rational n d) = toBuiltinData (n, d)``: ``Constr 0 [I n, I d]``.
* ``fromBuiltinData``: parse the pair (``Constr 0`` with at least two
  ``I`` fields, IsData/Instances.hs:30), give ``Nothing`` if ``d == 0``,
  otherwise ``unsafeRatio n d`` (Ratio.hs:203), which flips both signs when
  ``d < 0`` and divides both by ``euclid n d`` (Ratio.hs:346). So a script
  that receives ``Constr 0 [I 2, I -4]`` and re-encodes it sees
  ``Constr 0 [I -1, I 2]``.

``V3.Committee``'s quorum and ``V3.UpdateCommittee``'s new quorum are
``Rational`` (V3/Contexts.hs:252, :356).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..ast import PlutusData
from .is_data import (
    IsData,
    NoParse,
    integer_from_data,
    integer_to_data,
    pair_from_data,
    pair_to_data,
)

__all__ = ["Rational", "euclid", "ratio", "unsafe_ratio"]


def euclid(x: int, y: int) -> int:
    """``euclid`` (Ratio.hs:346): ``y == 0 -> x``, else ``euclid y (x `modInteger` y)``.

    ``modInteger`` rounds toward negative infinity, as Python's ``%`` does.
    """
    while y != 0:
        x, y = y, x % y
    return x


def _quot(a: int, b: int) -> int:
    """``quotientInteger``: truncate toward zero."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


@dataclass(frozen=True)
class Rational(IsData):
    """``data Rational = Rational Integer Integer`` (Ratio.hs:74).

    Build values with :func:`unsafe_ratio` or :func:`ratio` to keep the
    invariants; the constructor, like Haskell's (unexported) ``Rational``,
    does not normalise.
    """

    numerator: int
    denominator: int

    def to_data(self) -> PlutusData:
        """``toBuiltinData (Rational n d) = toBuiltinData (n, d)`` (Ratio.hs:156)."""
        return pair_to_data(
            (self.numerator, self.denominator), integer_to_data, integer_to_data
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Rational":
        """``FromData Rational`` (Ratio.hs:169): the pair, ``guard (d /= 0)``, ``unsafeRatio``."""
        n, den = pair_from_data(d, integer_from_data, integer_from_data)
        if den == 0:
            raise NoParse
        return unsafe_ratio(n, den)


def unsafe_ratio(n: int, d: int) -> Rational:
    """``unsafeRatio`` (Ratio.hs:203). Raises ``ZeroDivisionError`` where Haskell calls ``traceError``."""
    if d == 0:
        raise ZeroDivisionError("Ratio has zero denominator")
    if d < 0:
        return unsafe_ratio(-n, -d)
    g = euclid(n, d)
    return Rational(_quot(n, g), _quot(d, g))


def ratio(n: int, d: int):
    """``ratio`` (Ratio.hs:216): ``None`` for a zero denominator, else ``unsafeRatio n d``."""
    if d == 0:
        return None
    return unsafe_ratio(n, d)
