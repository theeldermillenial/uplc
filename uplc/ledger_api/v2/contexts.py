"""``PlutusLedgerApi.V2.Contexts``: ``TxInInfo``, ``TxInfo``, ``ScriptContext``.

plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V2/Contexts.hs``; ``Data``
shapes at Contexts.hs:279-281. ``ScriptPurpose`` is V1's (imported at
Contexts.hs:48). Against V1, ``TxInfo`` gains ``txInfoReferenceInputs`` and
``txInfoRedeemers``, and its withdrawals and datums become
``AssocMap.Map`` (``Map`` ``Data``) instead of association lists.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from ...ast import PlutusData
from ..assoc_map import Map
from ..is_data import (
    IsData,
    constr_fields,
    constr_to_data,
    integer_from_data,
    integer_to_data,
    list_from_data,
    list_to_data,
)
from ..v1.contexts import ScriptPurpose
from ..v1.credential import StakingCredential
from ..v1.crypto import PubKeyHash
from ..v1.dcert import DCert
from ..v1.interval import Interval
from ..v1.scripts import Datum, DatumHash, Redeemer
from ..v1.time import POSIXTime
from ..v1.tx import TxId, TxOutRef
from ..v1.value import Value
from .tx import TxOut

__all__ = ["ScriptContext", "ScriptPurpose", "TxInInfo", "TxInfo"]


def _to_data(x: IsData) -> PlutusData:
    return x.to_data()


@dataclass(frozen=True)
class TxInInfo(IsData):
    """V2 ``data TxInInfo = TxInInfo {txInInfoOutRef :: TxOutRef, txInInfoResolved :: TxOut}`` (Contexts.hs:66).

    Same shape as V1's, over the V2 ``TxOut`` (Contexts.hs:279).
    """

    tx_in_info_out_ref: TxOutRef
    tx_in_info_resolved: TxOut
    HASKELL_TYPE = "TxInInfo"
    HASKELL_CONSTRUCTOR = "TxInInfo"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [self.tx_in_info_out_ref.to_data(), self.tx_in_info_resolved.to_data()],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxInInfo":
        r, o = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(TxOutRef._from_data(r), TxOut._from_data(o))


@dataclass(frozen=True)
class TxInfo(IsData):
    """The V2 ``data TxInfo`` (Contexts.hs:80): ``Constr 0`` with these twelve fields, in order (Contexts.hs:280)."""

    tx_info_inputs: Tuple[TxInInfo, ...]
    tx_info_reference_inputs: Tuple[TxInInfo, ...]
    tx_info_outputs: Tuple[TxOut, ...]
    tx_info_fee: Value
    tx_info_mint: Value
    tx_info_dcert: Tuple[DCert, ...]
    tx_info_wdrl: "Map[StakingCredential, int]"
    tx_info_valid_range: "Interval[POSIXTime]"
    tx_info_signatories: Tuple[PubKeyHash, ...]
    tx_info_redeemers: "Map[ScriptPurpose, Redeemer]"
    tx_info_data: "Map[DatumHash, Datum]"
    tx_info_id: TxId
    HASKELL_TYPE = "TxInfo"
    HASKELL_CONSTRUCTOR = "TxInfo"
    CONSTR_INDEX = 0

    def __post_init__(self) -> None:
        for name in (
            "tx_info_inputs",
            "tx_info_reference_inputs",
            "tx_info_outputs",
            "tx_info_dcert",
            "tx_info_signatories",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                list_to_data(self.tx_info_inputs, _to_data),
                list_to_data(self.tx_info_reference_inputs, _to_data),
                list_to_data(self.tx_info_outputs, _to_data),
                self.tx_info_fee.to_data(),
                self.tx_info_mint.to_data(),
                list_to_data(self.tx_info_dcert, _to_data),
                self.tx_info_wdrl.to_data(_to_data, integer_to_data),
                self.tx_info_valid_range.to_data(),
                list_to_data(self.tx_info_signatories, _to_data),
                self.tx_info_redeemers.to_data(_to_data, _to_data),
                self.tx_info_data.to_data(_to_data, _to_data),
                self.tx_info_id.to_data(),
            ],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxInfo":
        (ins, refs, outs, fee, mint, dcert, wdrl, rng, sigs, rdmrs, dat, tid) = (
            constr_fields(d, cls.CONSTR_INDEX, 12)
        )
        return cls(
            list_from_data(ins, TxInInfo._from_data),
            list_from_data(refs, TxInInfo._from_data),
            list_from_data(outs, TxOut._from_data),
            Value._from_data(fee),
            Value._from_data(mint),
            list_from_data(dcert, DCert._from_data),
            Map._from_data(wdrl, StakingCredential._from_data, integer_from_data),
            Interval._from_data(rng, POSIXTime._from_data),
            list_from_data(sigs, PubKeyHash._from_data),
            Map._from_data(rdmrs, ScriptPurpose._from_data, Redeemer._from_data),
            Map._from_data(dat, DatumHash._from_data, Datum._from_data),
            TxId._from_data(tid),
        )


@dataclass(frozen=True)
class ScriptContext(IsData):
    """V2 ``data ScriptContext = ScriptContext {scriptContextTxInfo, scriptContextPurpose}`` (Contexts.hs:155).

    ``Constr 0 [txInfo, purpose]`` (Contexts.hs:281), over the V2 ``TxInfo``.
    """

    script_context_tx_info: TxInfo
    script_context_purpose: ScriptPurpose
    HASKELL_TYPE = "ScriptContext"
    HASKELL_CONSTRUCTOR = "ScriptContext"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                self.script_context_tx_info.to_data(),
                self.script_context_purpose.to_data(),
            ],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "ScriptContext":
        t, p = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(TxInfo._from_data(t), ScriptPurpose._from_data(p))
