"""``PlutusLedgerApi.V1.Credential`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Credential.hs``).

``Data`` shapes (Credential.hs:75-76):

* ``Credential``: ``PubKeyCredential pkh`` = ``Constr 0 [pkh]``,
  ``ScriptCredential sh`` = ``Constr 1 [sh]``;
* ``StakingCredential``: ``StakingHash cred`` = ``Constr 0 [cred]``,
  ``StakingPtr slot txIx certIx`` = ``Constr 1 [slot, txIx, certIx]``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...ast import PlutusData
from ..is_data import (
    IsData,
    NoParse,
    constr_fields,
    constr_index,
    constr_to_data,
    integer_from_data,
    integer_to_data,
)
from .crypto import PubKeyHash
from .scripts import ScriptHash

__all__ = [
    "Credential",
    "PubKeyCredential",
    "ScriptCredential",
    "StakingCredential",
    "StakingHash",
    "StakingPtr",
]


class Credential(IsData):
    """``data Credential = PubKeyCredential PubKeyHash | ScriptCredential ScriptHash`` (Credential.hs:30)."""

    __slots__ = ()
    HASKELL_TYPE = "Credential"

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Credential":
        i = constr_index(d)
        if i == PubKeyCredential.CONSTR_INDEX:
            (h,) = constr_fields(d, i, 1)
            return PubKeyCredential(PubKeyHash._from_data(h))
        if i == ScriptCredential.CONSTR_INDEX:
            (h,) = constr_fields(d, i, 1)
            return ScriptCredential(ScriptHash._from_data(h))
        raise NoParse


@dataclass(frozen=True)
class PubKeyCredential(Credential):
    """``PubKeyCredential PubKeyHash``: ``Constr 0`` (Credential.hs:75)."""

    pub_key_hash: PubKeyHash
    HASKELL_CONSTRUCTOR = "PubKeyCredential"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.pub_key_hash.to_data()])


@dataclass(frozen=True)
class ScriptCredential(Credential):
    """``ScriptCredential ScriptHash``: ``Constr 1`` (Credential.hs:75)."""

    script_hash: ScriptHash
    HASKELL_CONSTRUCTOR = "ScriptCredential"
    CONSTR_INDEX = 1

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.script_hash.to_data()])


class StakingCredential(IsData):
    """``data StakingCredential = StakingHash Credential | StakingPtr Integer Integer Integer`` (Credential.hs:43)."""

    __slots__ = ()
    HASKELL_TYPE = "StakingCredential"

    @classmethod
    def _from_data(cls, d: PlutusData) -> "StakingCredential":
        i = constr_index(d)
        if i == StakingHash.CONSTR_INDEX:
            (c,) = constr_fields(d, i, 1)
            return StakingHash(Credential._from_data(c))
        if i == StakingPtr.CONSTR_INDEX:
            a, b, c = constr_fields(d, i, 3)
            return StakingPtr(
                integer_from_data(a), integer_from_data(b), integer_from_data(c)
            )
        raise NoParse


@dataclass(frozen=True)
class StakingHash(StakingCredential):
    """``StakingHash Credential``: ``Constr 0`` (Credential.hs:76)."""

    credential: Credential
    HASKELL_CONSTRUCTOR = "StakingHash"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.credential.to_data()])


@dataclass(frozen=True)
class StakingPtr(StakingCredential):
    """``StakingPtr Integer Integer Integer``: ``Constr 1`` (Credential.hs:76).

    The slot number, the transaction index in the block and the certificate
    index in the transaction (``Integer`` on chain, no bounds).
    """

    slot: int
    tx_ix: int
    cert_ix: int
    HASKELL_CONSTRUCTOR = "StakingPtr"
    CONSTR_INDEX = 1

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                integer_to_data(self.slot),
                integer_to_data(self.tx_ix),
                integer_to_data(self.cert_ix),
            ],
        )
