"""``PlutusLedgerApi.V1.Contexts``: ``TxInInfo``, ``ScriptPurpose``, ``TxInfo``, ``ScriptContext``.

plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Contexts.hs``; the
``Data`` shapes are the splices at Contexts.hs:304-314. The helper functions
(``findOwnInput``, ``valueSpent``, ...) are on-chain code and not ported.

The V1 ``TxInfo`` keeps withdrawals and datums as association **lists**
(``[(StakingCredential, Integer)]``, ``[(DatumHash, Datum)]``): each entry is
a pair, ``Constr 0 [k, v]``, inside a ``List``. V2 changed both to
``AssocMap.Map`` (``Map`` ``Data``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Tuple

from ...ast import PlutusData
from ..is_data import (
    IsData,
    NoParse,
    constr_fields,
    constr_index,
    constr_to_data,
    integer_from_data,
    integer_to_data,
    list_from_data,
    list_to_data,
    pair_from_data,
    pair_to_data,
)
from .credential import StakingCredential
from .crypto import PubKeyHash
from .dcert import DCert
from .interval import Interval
from .scripts import Datum, DatumHash
from .time import POSIXTime
from .tx import TxId, TxOut, TxOutRef
from .value import CurrencySymbol, Value

__all__ = [
    "Certifying",
    "Minting",
    "Rewarding",
    "ScriptContext",
    "ScriptPurpose",
    "Spending",
    "TxInInfo",
    "TxInfo",
]


def _to_data(x: IsData) -> PlutusData:
    return x.to_data()


@dataclass(frozen=True)
class TxInInfo(IsData):
    """``data TxInInfo = TxInInfo {txInInfoOutRef :: TxOutRef, txInInfoResolved :: TxOut}`` (Contexts.hs:74).

    ``Constr 0 [outRef, resolved]`` (Contexts.hs:304).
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


class ScriptPurpose(IsData):
    """``data ScriptPurpose = Minting | Spending | Rewarding | Certifying`` (Contexts.hs:88).

    Indices from Contexts.hs:306-313. V2 reuses this type unchanged.
    """

    __slots__ = ()
    HASKELL_TYPE = "ScriptPurpose"

    @classmethod
    def _from_data(cls, d: PlutusData) -> "ScriptPurpose":
        i = constr_index(d)
        if i == Minting.CONSTR_INDEX:
            (x,) = constr_fields(d, i, 1)
            return Minting(CurrencySymbol._from_data(x))
        if i == Spending.CONSTR_INDEX:
            (x,) = constr_fields(d, i, 1)
            return Spending(TxOutRef._from_data(x))
        if i == Rewarding.CONSTR_INDEX:
            (x,) = constr_fields(d, i, 1)
            return Rewarding(StakingCredential._from_data(x))
        if i == Certifying.CONSTR_INDEX:
            (x,) = constr_fields(d, i, 1)
            return Certifying(DCert._from_data(x))
        raise NoParse


@dataclass(frozen=True)
class Minting(ScriptPurpose):
    """``Minting CurrencySymbol``: ``Constr 0``."""

    currency_symbol: CurrencySymbol
    HASKELL_CONSTRUCTOR = "Minting"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.currency_symbol.to_data()])


@dataclass(frozen=True)
class Spending(ScriptPurpose):
    """``Spending TxOutRef``: ``Constr 1``."""

    tx_out_ref: TxOutRef
    HASKELL_CONSTRUCTOR = "Spending"
    CONSTR_INDEX = 1

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.tx_out_ref.to_data()])


@dataclass(frozen=True)
class Rewarding(ScriptPurpose):
    """``Rewarding StakingCredential``: ``Constr 2``."""

    staking_credential: StakingCredential
    HASKELL_CONSTRUCTOR = "Rewarding"
    CONSTR_INDEX = 2

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.staking_credential.to_data()])


@dataclass(frozen=True)
class Certifying(ScriptPurpose):
    """``Certifying DCert``: ``Constr 3``."""

    dcert: DCert
    HASKELL_CONSTRUCTOR = "Certifying"
    CONSTR_INDEX = 3

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.dcert.to_data()])


def _tuple(xs: Iterable) -> tuple:
    return tuple(xs)


@dataclass(frozen=True)
class TxInfo(IsData):
    """The V1 ``data TxInfo`` (Contexts.hs:100): ``Constr 0`` with these ten fields, in order (Contexts.hs:305).

    Lists are stored as tuples. ``tx_info_wdrl`` and ``tx_info_data`` are
    association lists of pairs, as in Haskell.
    """

    tx_info_inputs: Tuple[TxInInfo, ...]
    tx_info_outputs: Tuple[TxOut, ...]
    tx_info_fee: Value
    tx_info_mint: Value
    tx_info_dcert: Tuple[DCert, ...]
    tx_info_wdrl: Tuple[Tuple[StakingCredential, int], ...]
    tx_info_valid_range: "Interval[POSIXTime]"
    tx_info_signatories: Tuple[PubKeyHash, ...]
    tx_info_data: Tuple[Tuple[DatumHash, Datum], ...]
    tx_info_id: TxId
    HASKELL_TYPE = "TxInfo"
    HASKELL_CONSTRUCTOR = "TxInfo"
    CONSTR_INDEX = 0

    def __post_init__(self) -> None:
        for name in (
            "tx_info_inputs",
            "tx_info_outputs",
            "tx_info_dcert",
            "tx_info_signatories",
        ):
            object.__setattr__(self, name, _tuple(getattr(self, name)))
        object.__setattr__(
            self, "tx_info_wdrl", tuple((k, v) for k, v in self.tx_info_wdrl)
        )
        object.__setattr__(
            self, "tx_info_data", tuple((k, v) for k, v in self.tx_info_data)
        )

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                list_to_data(self.tx_info_inputs, _to_data),
                list_to_data(self.tx_info_outputs, _to_data),
                self.tx_info_fee.to_data(),
                self.tx_info_mint.to_data(),
                list_to_data(self.tx_info_dcert, _to_data),
                list_to_data(
                    self.tx_info_wdrl,
                    lambda p: pair_to_data(p, _to_data, integer_to_data),
                ),
                self.tx_info_valid_range.to_data(),
                list_to_data(self.tx_info_signatories, _to_data),
                list_to_data(
                    self.tx_info_data, lambda p: pair_to_data(p, _to_data, _to_data)
                ),
                self.tx_info_id.to_data(),
            ],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "TxInfo":
        ins, outs, fee, mint, dcert, wdrl, rng, sigs, dat, tid = constr_fields(
            d, cls.CONSTR_INDEX, 10
        )
        return cls(
            list_from_data(ins, TxInInfo._from_data),
            list_from_data(outs, TxOut._from_data),
            Value._from_data(fee),
            Value._from_data(mint),
            list_from_data(dcert, DCert._from_data),
            list_from_data(
                wdrl,
                lambda p: pair_from_data(
                    p, StakingCredential._from_data, integer_from_data
                ),
            ),
            Interval._from_data(rng, POSIXTime._from_data),
            list_from_data(sigs, PubKeyHash._from_data),
            list_from_data(
                dat, lambda p: pair_from_data(p, DatumHash._from_data, Datum._from_data)
            ),
            TxId._from_data(tid),
        )


@dataclass(frozen=True)
class ScriptContext(IsData):
    """``data ScriptContext = ScriptContext {scriptContextTxInfo, scriptContextPurpose}`` (Contexts.hs:154).

    ``Constr 0 [txInfo, purpose]`` (Contexts.hs:314).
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
