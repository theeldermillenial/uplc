"""``PlutusLedgerApi.V1.Crypto`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Crypto.hs``)."""

from __future__ import annotations

from dataclasses import dataclass

from ...ast import PlutusData
from ..is_data import IsData, bytes_from_data, bytes_to_data

__all__ = ["PubKeyHash"]


@dataclass(frozen=True)
class PubKeyHash(IsData):
    """``newtype PubKeyHash = PubKeyHash {getPubKeyHash :: BuiltinByteString}`` (Crypto.hs:36).

    ``ToData``/``FromData`` are derived through the newtype: the bytes as ``B``.
    No length check (Haskell has none).
    """

    get_pub_key_hash: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.get_pub_key_hash)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "PubKeyHash":
        return cls(bytes_from_data(d))
