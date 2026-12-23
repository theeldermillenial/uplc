"""Saturating 64-bit costing arithmetic: ``Data.SatInt`` of plutus-core 1.71.0.0.

Haskell: ``plutus-core/satint/src/Data/SatInt.hs``. ``CostingInteger``,
``ExCPU`` and ``ExMemory`` are ``SatInt`` (``PlutusCore.Evaluation.Machine.ExMemory``,
Note [Integer types for costing]): an ``Int64`` whose ``+``, ``-`` and ``*``
return ``maxBound``/``minBound`` instead of wrapping on overflow, and whose
``fromInteger`` narrows out-of-range values to the nearest bound.

Every operation here takes in-range ``int``s and returns an in-range ``int``.
Clamping the exact result of one operation is the saturating result: an
overflowing ``plusSI``/``minusSI``/``timesSI`` returns the bound on the side of
the exact result (SatInt.hs:139-203). Saturation happens **per operation**, so
a costing formula must apply these in the order Haskell evaluates it; clamping
only the final total is not the same thing once a cost model parameter is
negative (the ledger allows any ``Int64``, ``Cardano.Ledger.Plutus.CostModels``).
"""

from __future__ import annotations

__all__ = [
    "MAX_BOUND",
    "MIN_BOUND",
    "from_integer",
    "plus",
    "minus",
    "times",
    "negate",
    "divided_by",
    "sum_sat",
]

#: ``maxBound :: SatInt`` (``Int64``).
MAX_BOUND = (1 << 63) - 1
#: ``minBound :: SatInt`` (``Int64``).
MIN_BOUND = -(1 << 63)


def from_integer(x: int) -> int:
    """``fromInteger`` (SatInt.hs:94-99): narrow an ``Integer`` to the bounds.

    This is also ``fromIntegral`` from ``Integer``/``Int``/``Natural`` into
    ``CostingInteger``, which the ``ExMemoryUsage`` instances use.
    """
    if x > MAX_BOUND:
        return MAX_BOUND
    if x < MIN_BOUND:
        return MIN_BOUND
    return x


def plus(a: int, b: int) -> int:
    """``plusSI`` (SatInt.hs:139-155)."""
    return from_integer(a + b)


def minus(a: int, b: int) -> int:
    """``minusSI`` (SatInt.hs:157-173)."""
    return from_integer(a - b)


def times(a: int, b: int) -> int:
    """``timesSI`` (SatInt.hs:175-203)."""
    return from_integer(a * b)


def negate(a: int) -> int:
    """``negate`` (SatInt.hs:83-86): ``negate minBound = maxBound``."""
    return from_integer(-a)


def divided_by(x: int, d: int) -> int:
    """``dividedBy`` (SatInt.hs:104-110): divide by a ``Natural``.

    A zero divisor gives ``maxBound``; a saturated ``x`` (either bound) is
    returned unaltered; otherwise ``x `div` d`` (floor division).
    """
    if d == 0:
        return MAX_BOUND
    if x == MAX_BOUND or x == MIN_BOUND:
        return x
    return x // d


def sum_sat(xs) -> int:
    """A left fold of :func:`plus` starting from the first element (``sumSI``, SatInt.hs:247-251)."""
    it = iter(xs)
    acc = next(it)
    for x in it:
        acc = from_integer(acc + x)
    return acc
