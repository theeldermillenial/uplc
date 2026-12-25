"""``PlutusLedgerApi.V1.Address`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Address.hs``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ...ast import PlutusData
from ..is_data import (
    IsData,
    constr_fields,
    constr_to_data,
    maybe_from_data,
    maybe_to_data,
)
from .credential import Credential, StakingCredential

__all__ = ["Address"]


@dataclass(frozen=True)
class Address(IsData):
    """``data Address = Address {addressCredential, addressStakingCredential}`` (Address.hs:34).

    ``makeIsDataSchemaIndexed ''Address [('Address, 0)]`` (Address.hs:87):
    ``Constr 0 [credential, maybe stakingCredential]``; ``None`` is ``Nothing``.
    """

    address_credential: Credential
    address_staking_credential: Optional[StakingCredential]
    HASKELL_TYPE = "Address"
    HASKELL_CONSTRUCTOR = "Address"
    CONSTR_INDEX = 0

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                self.address_credential.to_data(),
                maybe_to_data(self.address_staking_credential, lambda s: s.to_data()),
            ],
        )

    @classmethod
    def _from_data(cls, d: PlutusData) -> "Address":
        c, s = constr_fields(d, cls.CONSTR_INDEX, 2)
        return cls(
            Credential._from_data(c),
            maybe_from_data(s, StakingCredential._from_data),
        )
