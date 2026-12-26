"""``PlutusLedgerApi.V3.MintValue`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V3/MintValue.hs``).

``newtype MintValue = UnsafeMintValue {unMintValue :: Map CurrencySymbol (Map
TokenName Integer)}`` (MintValue.hs:64) derives ``ToData``/``FromData``
through the newtype (MintValue.hs:67), so its ``Data`` is exactly a
``Value``'s: a ``Map`` of ``Map``s, in stored order, duplicates kept, no
normalisation. A negative quantity is a burn (Note [MintValue vs Value]).

The V3 ``TxInfo`` invariant that ``txInfoMint`` holds no zero-quantity Ada
entry (V3/Contexts.hs:443-446, unlike the V1/V2 mint) is the ledger
translation's job: neither ``ToData`` nor ``FromData`` checks it, so
``from_data`` accepts a ``MintValue`` with an Ada entry, as Haskell does.

Ported helpers: ``emptyMintValue``, ``mintValueToMap``, ``mintValueMinted``
and ``mintValueBurned`` (MintValue.hs:103-137).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Tuple

from ...ast import PlutusData
from ..assoc_map import Map
from ..is_data import IsData, integer_from_data, integer_to_data
from ..v1.value import CurrencySymbol, TokenName, Value

__all__ = [
    "MintValue",
    "empty_mint_value",
    "mint_value_burned",
    "mint_value_minted",
    "mint_value_to_map",
]


def _inner_to_data(m: "Map[TokenName, int]") -> PlutusData:
    return m.to_data(lambda t: t.to_data(), integer_to_data)


def _inner_from_data(d: PlutusData) -> "Map[TokenName, int]":
    return Map._from_data(d, TokenName._from_data, integer_from_data)


@dataclass(frozen=True)
class MintValue(IsData):
    """``newtype MintValue = UnsafeMintValue {unMintValue :: ...}`` (MintValue.hs:64).

    Equality here is structural (same entries, same order); Haskell's
    ``Eq MintValue`` compares ``mintValueMinted`` and ``mintValueBurned``
    (MintValue.hs:72-74). See ``docs/divergences-ledger-api-types.md``.
    """

    un_mint_value: "Map[CurrencySymbol, Map[TokenName, int]]"

    def to_data(self) -> PlutusData:
        return self.un_mint_value.to_data(lambda c: c.to_data(), _inner_to_data)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "MintValue":
        return cls(Map._from_data(d, CurrencySymbol._from_data, _inner_from_data))


def empty_mint_value() -> MintValue:
    """``emptyMintValue = UnsafeMintValue Map.empty`` (MintValue.hs:103)."""
    return MintValue(Map())


def mint_value_to_map(m: MintValue) -> "Map[CurrencySymbol, Map[TokenName, int]]":
    """``mintValueToMap (UnsafeMintValue m) = m`` (MintValue.hs:107)."""
    return m.un_mint_value


def _filter_quantities(
    keep: Callable[[int], List[int]],
    values: "Map[CurrencySymbol, Map[TokenName, int]]",
) -> Value:
    """``filterQuantities`` (MintValue.hs:122): per currency, map ``keep`` over the
    quantities, drop currencies left with no tokens; order kept."""
    out: List[Tuple[CurrencySymbol, Map[TokenName, int]]] = []
    for currency, tokens in values:
        quantities = [(t, q2) for t, q in tokens for q2 in keep(q)]
        if quantities:
            out.append((currency, Map(quantities)))
    return Value(Map(out))


def mint_value_minted(m: MintValue) -> Value:
    """``mintValueMinted``: the positive quantities (MintValue.hs:112)."""
    return _filter_quantities(lambda x: [x] if x > 0 else [], m.un_mint_value)


def mint_value_burned(m: MintValue) -> Value:
    """``mintValueBurned``: the negative quantities, negated (MintValue.hs:118)."""
    return _filter_quantities(lambda x: [abs(x)] if x < 0 else [], m.un_mint_value)
