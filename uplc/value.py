"""The built-in ``Value`` type: a canonical nested map of currency -> token -> quantity.

Ported from SteelSwap/vibe-node (#183,
packages/vibe-cardano/src/vibe/cardano/plutus/core/value.py@0bd9fdc);
released under the MIT licence by the copyright holder for inclusion in uplc.

Haskell: ``PlutusCore.Value`` (plutus-core 1.71.0.0). ``Value`` became a
built-in type with builtin batch 6 (protocol version 11).

Invariants, enforced by :func:`build_value_with` exactly as ``buildValueWith``
does: currency symbols strictly ascending; token names strictly ascending
within a currency; no empty inner map; no zero quantity; keys at most
:data:`MAX_KEY_LEN` bytes (``k``); quantities in the signed 128-bit range
(``quantity``).

Haskell's ``Value`` also caches sizes and negative counts; they are pure
functions of the map, so they do not take part in equality here.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "MAX_KEY_LEN",
    "QUANTITY_MAX",
    "QUANTITY_MIN",
    "Value",
    "ValueBuildError",
    "build_value_with",
    "is_key",
    "is_quantity",
]

#: ``maxKeyLen = 32`` .
MAX_KEY_LEN = 32
#: ``minBound :: Quantity`` and ``maxBound :: Quantity``.
QUANTITY_MIN = -(2**127)
QUANTITY_MAX = 2**127 - 1


class ValueBuildError(ValueError):
    """A ``fail`` in ``buildValueWith``, ``k`` or ``quantity`` (Value.hs)."""


@dataclass(frozen=True)
class Value:
    """``Value``: ``Map K (Map K Quantity)`` in ascending key order.

    ``entries`` is ``toList``: ``((currency, ((token, quantity), ...)), ...)``.
    Build one with :func:`build_value_with`; the constructor does not
    re-check the invariants.
    """

    entries: tuple[tuple[bytes, tuple[tuple[bytes, int], ...]], ...] = ()

    def total_size(self) -> int:
        """``totalSize``: the number of (currency, token) entries."""
        return sum(len(tokens) for _, tokens in self.entries)


def is_key(b: bytes) -> bool:
    """``k``: a currency symbol or token name of at most 32 bytes."""
    return len(b) <= MAX_KEY_LEN


def is_quantity(i: int) -> bool:
    """``quantity``: a signed 128-bit integer."""
    return QUANTITY_MIN <= i <= QUANTITY_MAX


def build_value_with(
    ctx: str, outer: list[tuple[bytes, list[tuple[bytes, int]]]] | tuple
) -> Value:
    """``buildValueWith ctx pure pure``: validate a decoded entry list.

    The keys and quantities are assumed already range-checked by the caller,
    as the ``Flat``/``Serialise`` instances of ``K`` and ``Quantity`` do while
    decoding. Raises :class:`ValueBuildError` with
    Haskell's messages.
    """
    entries: list[tuple[bytes, tuple[tuple[bytes, int], ...]]] = []
    prev_currency: bytes | None = None
    for currency, inner in outer:
        if prev_currency is not None and not prev_currency < currency:
            raise ValueBuildError(f"{ctx}: currency symbols not strictly ascending")
        tokens: list[tuple[bytes, int]] = []
        prev_token: bytes | None = None
        for token, qty in inner:
            if prev_token is not None and not prev_token < token:
                raise ValueBuildError(f"{ctx}: token names not strictly ascending")
            if qty == 0:
                raise ValueBuildError(f"{ctx}: zero quantity")
            tokens.append((token, qty))
            prev_token = token
        if not tokens:
            raise ValueBuildError(f"{ctx}: empty inner map")
        entries.append((currency, tuple(tokens)))
        prev_currency = currency
    return Value(tuple(entries))
