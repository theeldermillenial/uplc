"""``PlutusLedgerApi.V1.Tx`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Tx.hs``).

``Data`` shapes (Tx.hs:169-171). Unlike V3's, the V1/V2 ``TxId`` is **not** a
bare bytestring: ``makeIsDataSchemaIndexed ''TxId [('TxId, 0)]`` makes it
``Constr 0 [B id]``. ``ScriptTag`` and ``RedeemerPtr`` (Tx.hs:79-90) are not
ported: no ``TxInfo`` holds them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ...ast import PlutusData
from ..is_data import (
    IsData,
    bytes_from_data,
    bytes_to_data,
    constr_fields,
    constr_to_data,
    integer_from_data,
    integer_to_data,
    maybe_from_data,
    maybe_to_data,
)
from .address import Address
from .scripts import DatumHash
from .value import Value

__all__ = ["TxId", "TxOut", "TxOutRef"]


@dataclass(frozen=True)
class TxId(IsData):
    """``newtype TxId = TxId {getTxId :: BuiltinByteString}`` (Tx.hs:62): ``Constr 0 [B id]`` (Tx.hs:169)."""

    get_tx_id: bytes
    HASKELL_TYPE = "TxId"
    HASKELL_CONSTRUCTOR = "TxId"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [bytes_to_data(self.get_tx_id)])

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxId":
        (b,) = constr_fields(d, cls.CONSTR_INDEX, 1)
        return cls(bytes_from_data(b))


@dataclass(frozen=True)
class TxOutRef(IsData):
    """``data TxOutRef = TxOutRef {txOutRefId :: TxId, txOutRefIdx :: Integer}`` (Tx.hs:95).

    ``Constr 0 [txId, idx]`` (Tx.hs:171).
    """

    tx_out_ref_id: TxId
    tx_out_ref_idx: int
    HASKELL_TYPE = "TxOutRef"
    HASKELL_CONSTRUCTOR = "TxOutRef"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [self.tx_out_ref_id.to_data(), integer_to_data(self.tx_out_ref_idx)],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxOutRef":
        i, x = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(TxId._from_data(i), integer_from_data(x))


@dataclass(frozen=True)
class TxOut(IsData):
    """V1 ``data TxOut = TxOut {txOutAddress, txOutValue, txOutDatumHash :: Maybe DatumHash}`` (Tx.hs:111).

    ``Constr 0 [address, value, maybe datumHash]`` (Tx.hs:170).
    """

    tx_out_address: Address
    tx_out_value: Value
    tx_out_datum_hash: Optional[DatumHash]
    HASKELL_TYPE = "TxOut"
    HASKELL_CONSTRUCTOR = "TxOut"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                self.tx_out_address.to_data(),
                self.tx_out_value.to_data(),
                maybe_to_data(self.tx_out_datum_hash, lambda h: h.to_data()),
            ],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxOut":
        a, v, h = constr_fields(d, cls.CONSTR_INDEX, 3)
        return cls(
            Address._from_data(a),
            Value._from_data(v),
            maybe_from_data(h, DatumHash._from_data),
        )
