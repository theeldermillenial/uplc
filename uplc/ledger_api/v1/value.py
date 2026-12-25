"""``PlutusLedgerApi.V1.Value``: the types and their ``ToData``/``FromData``.

plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Value.hs``. The value
arithmetic is not ported: the ledger builds the ``Value`` (``transValue``,
``transMintValue``) and the script sees its ``Data``.

``Value`` is ``newtype Value = Value {getValue :: Map CurrencySymbol (Map
TokenName Integer)}`` (Value.hs:275) over ``PlutusTx.AssocMap``, so its
``Data`` is a ``Map`` of ``Map``s in the stored order, duplicates kept, with
no normalisation in ``ToData`` or ``FromData`` (zero quantities and empty
inner maps are kept as given; the V1/V2 translation's zero-Ada entry in the
mint field is the ledger's choice, not this type's).
"""

from __future__ import annotations

from dataclasses import dataclass

from ...ast import PlutusData
from ..assoc_map import Map
from ..is_data import (
    IsData,
    bytes_from_data,
    bytes_to_data,
    integer_from_data,
    integer_to_data,
)

__all__ = ["CurrencySymbol", "Lovelace", "TokenName", "Value"]


@dataclass(frozen=True)
class CurrencySymbol(IsData):
    """``newtype CurrencySymbol = CurrencySymbol {unCurrencySymbol :: BuiltinByteString}`` (Value.hs:114).

    The empty bytestring is Ada (``adaSymbol``). Newtype-derived ``ToData``: ``B``.
    """

    un_currency_symbol: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.un_currency_symbol)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "CurrencySymbol":
        return cls(bytes_from_data(d))


@dataclass(frozen=True)
class TokenName(IsData):
    """``newtype TokenName = TokenName {unTokenName :: BuiltinByteString}`` (Value.hs:154).

    Newtype-derived ``ToData``: ``B``.
    """

    un_token_name: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.un_token_name)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TokenName":
        return cls(bytes_from_data(d))


def _inner_to_data(m: "Map[TokenName, int]") -> PlutusData:
    return m.to_data(lambda t: t.to_data(), integer_to_data)


def _inner_from_data(d: PlutusData) -> "Map[TokenName, int]":
    return Map._from_data(d, TokenName._from_data, integer_from_data)


@dataclass(frozen=True)
class Value(IsData):
    """``newtype Value = Value {getValue :: Map CurrencySymbol (Map TokenName Integer)}`` (Value.hs:275).

    ``ToData``/``FromData`` derived through the newtype (Value.hs:278), so
    those of ``PlutusTx.AssocMap.Map`` (:mod:`uplc.ledger_api.assoc_map`).
    """

    get_value: "Map[CurrencySymbol, Map[TokenName, int]]"

    def to_data(self) -> PlutusData:
        return self.get_value.to_data(lambda c: c.to_data(), _inner_to_data)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Value":
        return cls(Map._from_data(d, CurrencySymbol._from_data, _inner_from_data))


@dataclass(frozen=True)
class Lovelace(IsData):
    """``newtype Lovelace = Lovelace {getLovelace :: Integer}`` (Value.hs:621).

    ``ToData``/``FromData`` derived through the newtype: ``I``. The V3
    ``TxInfo`` fee, withdrawals, deposits and treasury fields are ``Lovelace``
    (V3/Contexts.hs:436); V1 and V2 do not use it.
    """

    get_lovelace: int

    def to_data(self) -> PlutusData:
        return integer_to_data(self.get_lovelace)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Lovelace":
        return cls(integer_from_data(d))
