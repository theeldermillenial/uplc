"""``PlutusLedgerApi.V1.DCert`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/DCert.hs``).

``data DCert`` (DCert.hs:53), indices from ``makeIsDataSchemaIndexed ''DCert``
(DCert.hs:83-92):

| constructor | index | fields |
|---|---|---|
| ``DCertDelegRegKey`` | 0 | ``StakingCredential`` |
| ``DCertDelegDeRegKey`` | 1 | ``StakingCredential`` |
| ``DCertDelegDelegate`` | 2 | delegator ``StakingCredential``, delegatee ``PubKeyHash`` |
| ``DCertPoolRegister`` | 3 | pool id ``PubKeyHash``, pool VRF ``PubKeyHash`` |
| ``DCertPoolRetire`` | 4 | ``PubKeyHash``, epoch ``Integer`` |
| ``DCertGenesis`` | 5 | none |
| ``DCertMir`` | 6 | none |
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
from .credential import StakingCredential
from .crypto import PubKeyHash

__all__ = [
    "DCert",
    "DCertDelegDeRegKey",
    "DCertDelegDelegate",
    "DCertDelegRegKey",
    "DCertGenesis",
    "DCertMir",
    "DCertPoolRegister",
    "DCertPoolRetire",
]


class DCert(IsData):
    """``data DCert`` (DCert.hs:53): a digest of a ledger certificate."""

    __slots__ = ()
    HASKELL_TYPE = "DCert"

    @classmethod
    def _from_data(cls, d: PlutusData) -> "DCert":
        i = constr_index(d)
        if i == DCertDelegRegKey.CONSTR_INDEX:
            (s,) = constr_fields(d, i, 1)
            return DCertDelegRegKey(StakingCredential._from_data(s))
        if i == DCertDelegDeRegKey.CONSTR_INDEX:
            (s,) = constr_fields(d, i, 1)
            return DCertDelegDeRegKey(StakingCredential._from_data(s))
        if i == DCertDelegDelegate.CONSTR_INDEX:
            s, p = constr_fields(d, i, 2)
            return DCertDelegDelegate(
                StakingCredential._from_data(s), PubKeyHash._from_data(p)
            )
        if i == DCertPoolRegister.CONSTR_INDEX:
            p, v = constr_fields(d, i, 2)
            return DCertPoolRegister(PubKeyHash._from_data(p), PubKeyHash._from_data(v))
        if i == DCertPoolRetire.CONSTR_INDEX:
            p, e = constr_fields(d, i, 2)
            return DCertPoolRetire(PubKeyHash._from_data(p), integer_from_data(e))
        if i == DCertGenesis.CONSTR_INDEX:
            constr_fields(d, i, 0)
            return DCertGenesis()
        if i == DCertMir.CONSTR_INDEX:
            constr_fields(d, i, 0)
            return DCertMir()
        raise NoParse


@dataclass(frozen=True)
class DCertDelegRegKey(DCert):
    """``DCertDelegRegKey StakingCredential``: ``Constr 0``."""

    staking_credential: StakingCredential
    HASKELL_CONSTRUCTOR = "DCertDelegRegKey"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.staking_credential.to_data()])


@dataclass(frozen=True)
class DCertDelegDeRegKey(DCert):
    """``DCertDelegDeRegKey StakingCredential``: ``Constr 1``."""

    staking_credential: StakingCredential
    HASKELL_CONSTRUCTOR = "DCertDelegDeRegKey"
    CONSTR_INDEX = 1

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [self.staking_credential.to_data()])


@dataclass(frozen=True)
class DCertDelegDelegate(DCert):
    """``DCertDelegDelegate StakingCredential PubKeyHash``: ``Constr 2`` (delegator, delegatee)."""

    delegator: StakingCredential
    delegatee: PubKeyHash
    HASKELL_CONSTRUCTOR = "DCertDelegDelegate"
    CONSTR_INDEX = 2

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX, [self.delegator.to_data(), self.delegatee.to_data()]
        )


@dataclass(frozen=True)
class DCertPoolRegister(DCert):
    """``DCertPoolRegister PubKeyHash PubKeyHash``: ``Constr 3`` (pool id, pool VRF)."""

    pool_id: PubKeyHash
    pool_vrf: PubKeyHash
    HASKELL_CONSTRUCTOR = "DCertPoolRegister"
    CONSTR_INDEX = 3

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX, [self.pool_id.to_data(), self.pool_vrf.to_data()]
        )


@dataclass(frozen=True)
class DCertPoolRetire(DCert):
    """``DCertPoolRetire PubKeyHash Integer``: ``Constr 4`` (pool id, retirement epoch)."""

    pool_id: PubKeyHash
    epoch: int
    HASKELL_CONSTRUCTOR = "DCertPoolRetire"
    CONSTR_INDEX = 4

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX, [self.pool_id.to_data(), integer_to_data(self.epoch)]
        )


@dataclass(frozen=True)
class DCertGenesis(DCert):
    """``DCertGenesis``: ``Constr 5 []``."""

    HASKELL_CONSTRUCTOR = "DCertGenesis"
    CONSTR_INDEX = 5

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [])


@dataclass(frozen=True)
class DCertMir(DCert):
    """``DCertMir``: ``Constr 6 []``."""

    HASKELL_CONSTRUCTOR = "DCertMir"
    CONSTR_INDEX = 6

    def to_data(self) -> PlutusData:
        return constr_to_data(self.CONSTR_INDEX, [])
