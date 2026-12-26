"""``PlutusLedgerApi.V1.Scripts`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Scripts.hs``).

All five are newtypes whose ``ToData``/``FromData`` are derived through the
newtype: the hashes are their bytes as ``B``; ``Datum`` and ``Redeemer`` are
the wrapped ``BuiltinData`` itself, so their ``FromData`` accepts any ``Data``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...ast import PlutusData
from ..is_data import IsData, bytes_from_data, bytes_to_data

__all__ = ["Datum", "DatumHash", "Redeemer", "RedeemerHash", "ScriptHash"]


@dataclass(frozen=True)
class Datum(IsData):
    """``newtype Datum = Datum {getDatum :: BuiltinData}`` (Scripts.hs:64)."""

    get_datum: PlutusData

    def to_data(self) -> PlutusData:
        return self.get_datum

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Datum":
        return cls(d)


@dataclass(frozen=True)
class Redeemer(IsData):
    """``newtype Redeemer = Redeemer {getRedeemer :: BuiltinData}`` (Scripts.hs:78)."""

    get_redeemer: PlutusData

    def to_data(self) -> PlutusData:
        return self.get_redeemer

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Redeemer":
        return cls(d)


@dataclass(frozen=True)
class ScriptHash(IsData):
    """``newtype ScriptHash = ScriptHash {getScriptHash :: BuiltinByteString}`` (Scripts.hs:96)."""

    get_script_hash: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.get_script_hash)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "ScriptHash":
        return cls(bytes_from_data(d))


@dataclass(frozen=True)
class DatumHash(IsData):
    """``newtype DatumHash = DatumHash BuiltinByteString`` (Scripts.hs:118).

    Haskell has no field accessor; ``get_datum_hash`` names the bytes.
    """

    get_datum_hash: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.get_datum_hash)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "DatumHash":
        return cls(bytes_from_data(d))


@dataclass(frozen=True)
class RedeemerHash(IsData):
    """``newtype RedeemerHash = RedeemerHash BuiltinByteString`` (Scripts.hs:140).

    Haskell has no field accessor; ``get_redeemer_hash`` names the bytes.
    """

    get_redeemer_hash: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.get_redeemer_hash)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "RedeemerHash":
        return cls(bytes_from_data(d))
