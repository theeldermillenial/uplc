"""``PlutusLedgerApi.V3.Tx`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V3/Tx.hs``).

V3 redefines ``TxId`` and ``TxOutRef``. The difference from V1/V2 is the
``TxId`` ``Data``: V3's ``TxId`` derives ``ToData``/``FromData`` through the
newtype (Tx.hs:43), so it is the bare bytestring ``B id``, where V1's is
``Constr 0 [B id]`` (``makeIsDataSchemaIndexed ''TxId``, V1/Tx.hs:169).
V3.Tx.hs has no ``TxId`` splice, only ``makeLift ''TxId`` (Tx.hs:80).
``TxOutRef`` keeps the shape ``Constr 0 [txId, idx]`` (Tx.hs:81), over the
V3 ``TxId``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...ast import PlutusData
from ..is_data import (
    IsData,
    bytes_from_data,
    bytes_to_data,
    constr_fields,
    constr_to_data,
    integer_from_data,
    integer_to_data,
)

__all__ = ["TxId", "TxOutRef"]


@dataclass(frozen=True)
class TxId(IsData):
    """V3 ``newtype TxId = TxId {getTxId :: BuiltinByteString}`` (Tx.hs:40): ``B id``.

    No length check (Haskell has none: "a simple type without any validation").
    """

    get_tx_id: bytes

    def to_data(self) -> PlutusData:
        return bytes_to_data(self.get_tx_id)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxId":
        return cls(bytes_from_data(d))


@dataclass(frozen=True)
class TxOutRef(IsData):
    """V3 ``data TxOutRef = TxOutRef {txOutRefId :: TxId, txOutRefIdx :: Integer}`` (Tx.hs:63).

    ``makeIsDataSchemaIndexed ''TxOutRef [('TxOutRef, 0)]`` (Tx.hs:81):
    ``Constr 0 [B id, I idx]``.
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
