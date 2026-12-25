"""``PlutusLedgerApi.V2.Tx`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V2/Tx.hs``).

V2 keeps V1's ``TxId`` and ``TxOutRef`` (re-exported from
``PlutusLedgerApi.V1.Tx``, Tx.hs:48) and replaces ``TxOut``: the datum is an
``OutputDatum`` and the output can name a reference script.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ...ast import PlutusData
from ..is_data import (
    IsData,
    NoParse,
    constr_fields,
    constr_index,
    constr_to_data,
    maybe_from_data,
    maybe_to_data,
)
from ..v1.address import Address
from ..v1.scripts import Datum, DatumHash, ScriptHash
from ..v1.tx import TxId, TxOutRef
from ..v1.value import Value

__all__ = [
    "NoOutputDatum",
    "OutputDatum",
    "OutputDatumHash",
    "OutputDatumInline",
    "TxId",
    "TxOut",
    "TxOutRef",
]


class OutputDatum(IsData):
    """``data OutputDatum = NoOutputDatum | OutputDatumHash DatumHash | OutputDatum Datum`` (Tx.hs:66).

    Indices from Tx.hs:155-161. The Haskell constructor ``OutputDatum`` (an
    inline datum) shares its type's name; here it is :class:`OutputDatumInline`.
    """

    __slots__ = ()
    HASKELL_TYPE = "OutputDatum"

    @classmethod
    def _from_data(cls, d: PlutusData) -> "OutputDatum":
        i = constr_index(d)
        if i == NoOutputDatum.CONSTR_INDEX:
            constr_fields(d, i, 0)
            return NoOutputDatum()
        if i == OutputDatumHash.CONSTR_INDEX:
            (h,) = constr_fields(d, i, 1)
            return OutputDatumHash(DatumHash._from_data(h))
        if i == OutputDatumInline.CONSTR_INDEX:
            (x,) = constr_fields(d, i, 1)
            return OutputDatumInline(Datum._from_data(x))
        raise NoParse


@dataclass(frozen=True)
class NoOutputDatum(OutputDatum):
    """``NoOutputDatum``: ``Constr 0 []``."""

    HASKELL_CONSTRUCTOR = "NoOutputDatum"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [])


@dataclass(frozen=True)
class OutputDatumHash(OutputDatum):
    """``OutputDatumHash DatumHash``: ``Constr 1 [hash]``."""

    datum_hash: DatumHash
    HASKELL_CONSTRUCTOR = "OutputDatumHash"
    CONSTR_INDEX = 1

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.datum_hash.to_data()])


@dataclass(frozen=True)
class OutputDatumInline(OutputDatum):
    """Haskell's ``OutputDatum Datum`` constructor (an inline datum): ``Constr 2 [datum]``."""

    datum: Datum
    HASKELL_CONSTRUCTOR = "OutputDatum"
    CONSTR_INDEX = 2

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.datum.to_data()])


@dataclass(frozen=True)
class TxOut(IsData):
    """V2 ``data TxOut = TxOut {txOutAddress, txOutValue, txOutDatum, txOutReferenceScript}`` (Tx.hs:79).

    ``Constr 0 [address, value, outputDatum, maybe scriptHash]`` (Tx.hs:162).
    """

    tx_out_address: Address
    tx_out_value: Value
    tx_out_datum: OutputDatum
    tx_out_reference_script: Optional[ScriptHash]
    HASKELL_TYPE = "TxOut"
    HASKELL_CONSTRUCTOR = "TxOut"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                self.tx_out_address.to_data(),
                self.tx_out_value.to_data(),
                self.tx_out_datum.to_data(),
                maybe_to_data(self.tx_out_reference_script, lambda s: s.to_data()),
            ],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxOut":
        a, v, o, s = constr_fields(d, cls.CONSTR_INDEX, 4)
        return cls(
            Address._from_data(a),
            Value._from_data(v),
            OutputDatum._from_data(o),
            maybe_from_data(s, ScriptHash._from_data),
        )
