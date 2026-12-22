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
    "POLICY_FILTER_MAX_SIZE",
    "QUANTITY_MAX",
    "QUANTITY_MIN",
    "VALUE_DATA_MAX_SIZE",
    "Value",
    "ValueBuildError",
    "ValueError_",
    "build_value_with",
    "insert_coin",
    "is_key",
    "is_quantity",
    "lookup_coin",
    "max_depth",
    "max_inner_size",
    "negative_amounts",
    "outer_depth",
    "scale_value",
    "total_size",
    "union_value",
    "value_contains",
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


# --- The batch-6 Value builtins ------------------------------------------------------
#
# Each function below is the denotation of one builtin from ``PlutusCore.Value``
# (plutus-core 1.71.0.0, ``plutus-core/plutus-core/src/PlutusCore/Value.hs``)
# working on ``entries`` (``toList``). A ``fail`` in the ``BuiltinResult`` monad
# raises :class:`ValueError_`, which the machine reports as an evaluation failure.

Entries = tuple  # tuple[tuple[bytes, tuple[tuple[bytes, int], ...]], ...]

#: ``valueDataMaxSize = 40_000`` (Value.hs:585-586).
VALUE_DATA_MAX_SIZE = 40_000
#: ``policyFilterMaxSize = 8191`` (Value.hs:468-469).
POLICY_FILTER_MAX_SIZE = 8191


class ValueError_(ValueError):
    """A ``fail`` in one of the ``Value`` builtins (an evaluation failure)."""


def total_size(entries: Entries) -> int:
    """``totalSize`` (Value.hs:309-311): the number of (currency, token) entries."""
    return sum(len(tokens) for _, tokens in entries)


def max_inner_size(entries: Entries) -> int:
    """``maxInnerSize`` (Value.hs:314-316): the size of the largest inner map, 0 if empty."""
    return max((len(tokens) for _, tokens in entries), default=0)


def negative_amounts(entries: Entries) -> int:
    """``negativeAmounts`` (Value.hs:318-320): how many quantities are negative."""
    return sum(1 for _, tokens in entries for _, q in tokens if q < 0)


def max_depth(entries: Entries) -> int:
    """``ExMemoryUsage ValueMaxDepth`` (ExMemoryUsage.hs:472-482).

    ``integerLog2 m + 1`` for the outer size ``m`` plus ``integerLog2 k + 1``
    for the largest inner size ``k``, each 0 when the size is 0
    (``integerLog2 n + 1`` is ``n.bit_length()`` for ``n > 0``).
    """
    return len(entries).bit_length() + max_inner_size(entries).bit_length()


def outer_depth(entries: Entries) -> int:
    """``ExMemoryUsage ValueOuterDepth`` (ExMemoryUsage.hs:443-451): 1 for the empty Value."""
    n = len(entries)
    return n.bit_length() if n > 0 else 1


def _to_dict(entries: Entries) -> dict:
    return {c: dict(tokens) for c, tokens in entries}


def _from_dict(d: dict) -> Entries:
    """``pack'`` of an already-normalised map: sort keys, drop nothing."""
    return tuple((c, tuple(sorted(d[c].items()))) for c in sorted(d) if d[c])


def insert_coin(
    currency: bytes, token: bytes, amount: int, entries: Entries
) -> Entries:
    """``insertCoin`` (Value.hs:382-421).

    A zero ``amount`` deletes the entry (``deleteCoin``) *without* checking the
    key lengths; otherwise both keys must be at most 32 bytes and the amount a
    signed 128-bit integer, and the entry is set (not added to).
    """
    if amount == 0:
        return delete_coin(currency, token, entries)
    if not is_key(currency):
        raise ValueError_(f"insertCoin: invalid currency: {list(currency)}")
    if not is_key(token):
        raise ValueError_(f"insertCoin: invalid token: {list(token)}")
    if not is_quantity(amount):
        raise ValueError_(f"insertCoin: quantity out of bounds: {amount}")
    d = _to_dict(entries)
    d.setdefault(currency, {})[token] = amount
    return _from_dict(d)


def delete_coin(currency: bytes, token: bytes, entries: Entries) -> Entries:
    """``deleteCoin`` (Value.hs:424-450): remove one entry, and the currency if it empties."""
    d = _to_dict(entries)
    inner = d.get(currency)
    if inner is None or token not in inner:
        return entries
    del inner[token]
    return _from_dict(d)


def lookup_coin(currency: bytes, token: bytes, entries: Entries) -> int:
    """``lookupCoin`` (Value.hs:453-457): the quantity, or 0. Keys are not length-checked."""
    for c, tokens in entries:
        if c == currency:
            for t, q in tokens:
                if t == token:
                    return q
            return 0
    return 0


def value_contains(entries1: Entries, entries2: Entries) -> bool:
    """``valueContains`` (Value.hs:532-543).

    Fails if either Value holds a negative amount. Otherwise ``True`` iff every
    ``(currency, token, quantity)`` of the second is matched in the first by a
    quantity at least as large.
    """
    if negative_amounts(entries1) > 0:
        raise ValueError_("valueContains: first value contains negative amounts")
    if negative_amounts(entries2) > 0:
        raise ValueError_("valueContains: second value contains negative amounts")
    if total_size(entries1) < total_size(entries2):
        return False
    d1 = _to_dict(entries1)
    for c, tokens in entries2:
        inner = d1.get(c)
        if inner is None:
            return False
        for t, q in tokens:
            have = inner.get(t)
            if have is None or not q <= have:
                return False
    return True


def union_value(entries1: Entries, entries2: Entries) -> Entries:
    """``unionValue`` (Value.hs:553-583): pointwise sum.

    Entries that sum to zero are dropped, and so are currencies left empty.
    Any sum outside the signed 128-bit range fails.
    """
    if total_size(entries1) == 0:
        return entries2
    if total_size(entries2) == 0:
        return entries1
    d = _to_dict(entries1)
    for c, tokens in entries2:
        inner = d.setdefault(c, {})
        for t, q in tokens:
            if t in inner:
                z = inner[t] + q
                if not is_quantity(z):
                    raise ValueError_(
                        "unionValue: quantity is out of the signed 128-bit integer bounds"
                    )
                if z == 0:
                    del inner[t]
                else:
                    inner[t] = z
            else:
                inner[t] = q
    return _from_dict(d)


def scale_value(c: int, entries: Entries) -> Entries:
    """``scaleValue`` (Value.hs:649-674): multiply every quantity; 0 gives the empty Value.

    Any product outside the signed 128-bit range fails.
    """
    if c == 0:
        return ()
    out = []
    for currency, tokens in entries:
        scaled = []
        for t, q in tokens:
            z = c * q
            if not is_quantity(z):
                raise ValueError_(f"scaleValue: quantity out of bounds: {c} * {q}")
            scaled.append((t, z))
        out.append((currency, tuple(scaled)))
    return tuple(out)
