"""``PlutusLedgerApi.V3.Contexts``: the PlutusV3 ``TxInfo``, ``ScriptInfo``, ``ScriptContext`` and the CIP-1694 types.

plutus-ledger-api 1.71.0.0 (tag ``1.71.0.0``, commit ``261766ad``),
``src/PlutusLedgerApi/V3/Contexts.hs``. Every type here has a
``makeIsDataSchemaIndexed`` splice (Contexts.hs:631-748) except the three
credential newtypes and ``ChangedParameters``, whose ``ToData``/``FromData``
are derived through the newtype (Contexts.hs:86-157, :321-332).

Against V2, the V3 ``TxInfo`` (Contexts.hs:436, ``Constr 0`` with sixteen
fields, Contexts.hs:745):

* ``txInfoFee`` is ``Lovelace`` (``I``), not a ``Value``;
* ``txInfoMint`` is a ``MintValue`` (no zero-quantity Ada entry, a ledger
  invariant that ``FromData`` does not check);
* ``txInfoTxCerts`` are the Conway ``TxCert``s, not ``DCert``s;
* ``txInfoWdrl`` is keyed by ``Credential``, not ``StakingCredential``,
  with ``Lovelace`` amounts;
* ``txInfoRedeemers`` is keyed by the V3 ``ScriptPurpose``;
* ``txInfoId`` is the V3 ``TxId``, a bare ``B`` (V3/Tx.hs:43);
* four fields are new: ``txInfoVotes``, ``txInfoProposalProcedures``,
  ``txInfoCurrentTreasuryAmount``, ``txInfoTreasuryDonation``.

The V3 ``ScriptContext`` (Contexts.hs:485, :748) is ``Constr 0 [txInfo,
redeemer, scriptInfo]``: the redeemer is inside the context (a V3 script takes
the context as its only argument), and the purpose is a ``ScriptInfo``,
which for spending carries the optional datum, where the redeemer map keys
are ``ScriptPurpose``s.

Constructor classes keep the Haskell names. Two Haskell constructors share
their type's name; here they are :class:`DRepWithCredential` (``DRep
DRepCredential``) and, as before, the record types themselves.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Callable, ClassVar, Dict, Optional, Tuple, Type

from ...ast import PlutusData
from ..assoc_map import Map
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
    maybe_from_data,
    maybe_to_data,
)
from ..ratio import Rational
from ..v1.credential import Credential
from ..v1.crypto import PubKeyHash
from ..v1.interval import Interval
from ..v1.scripts import Datum, DatumHash, Redeemer, ScriptHash
from ..v1.time import POSIXTime
from ..v1.value import CurrencySymbol, Lovelace
from ..v2.tx import TxOut
from .mint_value import MintValue
from .tx import TxId, TxOutRef

__all__ = [
    "Abstain",
    "Certifying",
    "CertifyingScript",
    "ChangedParameters",
    "ColdCommitteeCredential",
    "Committee",
    "CommitteeVoter",
    "Constitution",
    "DRep",
    "DRepAlwaysAbstain",
    "DRepAlwaysNoConfidence",
    "DRepCredential",
    "DRepVoter",
    "DRepWithCredential",
    "DelegStake",
    "DelegStakeVote",
    "DelegVote",
    "Delegatee",
    "GovernanceAction",
    "GovernanceActionId",
    "HardForkInitiation",
    "HotCommitteeCredential",
    "InfoAction",
    "Minting",
    "MintingScript",
    "NewConstitution",
    "NoConfidence",
    "ParameterChange",
    "ProposalProcedure",
    "Proposing",
    "ProposingScript",
    "ProtocolVersion",
    "Rewarding",
    "RewardingScript",
    "ScriptContext",
    "ScriptInfo",
    "ScriptPurpose",
    "Spending",
    "SpendingScript",
    "StakePoolVoter",
    "TreasuryWithdrawals",
    "TxCert",
    "TxCertAuthHotCommittee",
    "TxCertDelegStaking",
    "TxCertPoolRegister",
    "TxCertPoolRetire",
    "TxCertRegDRep",
    "TxCertRegDeleg",
    "TxCertRegStaking",
    "TxCertResignColdCommittee",
    "TxCertUnRegDRep",
    "TxCertUnRegStaking",
    "TxCertUpdateDRep",
    "TxInInfo",
    "TxInfo",
    "UpdateCommittee",
    "Vote",
    "VoteNo",
    "VoteYes",
    "Voter",
    "Voting",
    "VotingScript",
]

Encoder = Callable[[Any], PlutusData]
Decoder = Callable[[PlutusData], Any]
Codec = Tuple[Encoder, Decoder]


# --- field codecs (the ToData/FromData instance of each field's type) -----------


def _is(t: Type[IsData]) -> Codec:
    return (lambda x: x.to_data(), t._from_data)


_INT: Codec = (integer_to_data, integer_from_data)


def _list(c: Codec) -> Codec:
    enc, dec = c
    return (lambda xs: list_to_data(xs, enc), lambda d: list_from_data(d, dec))


def _maybe(c: Codec) -> Codec:
    enc, dec = c
    return (lambda x: maybe_to_data(x, enc), lambda d: maybe_from_data(d, dec))


def _map(k: Codec, v: Codec) -> Codec:
    ek, dk = k
    ev, dv = v
    return (lambda m: m.to_data(ek, ev), lambda d: Map._from_data(d, dk, dv))


class _Con(IsData):
    """A constructor of a ``makeIsDataSchemaIndexed`` type.

    ``CODECS`` holds one (``toBuiltinData``, ``fromBuiltinData``) pair per
    field, in declaration order. ``to_data`` is ``mkConstrCreateExpr``
    (``Constr CONSTR_INDEX [toBuiltinData f | f <- fields]``, IsData/TH.hs:47);
    ``_decode`` is ``mkConstrPartsMatchPattern`` (IsData/TH.hs:51) through
    :func:`~uplc.ledger_api.is_data.constr_fields`: the index must match,
    at least ``len(CODECS)`` fields, extra trailing fields ignored.
    """

    __slots__ = ()
    CODECS: ClassVar[Tuple[Codec, ...]] = ()

    def to_data(self) -> PlutusData:
        return constr_to_data(
            self.CONSTR_INDEX,
            [
                enc(getattr(self, f.name))
                for f, (enc, _) in zip(fields(self), self.CODECS)  # type: ignore[arg-type]
            ],
        )

    @classmethod
    def _decode(cls, d: PlutusData) -> Any:
        raw = constr_fields(d, cls.CONSTR_INDEX, len(cls.CODECS))
        return cls(*(dec(x) for x, (_, dec) in zip(raw, cls.CODECS)))

    @classmethod
    def _from_data(cls, d: PlutusData) -> Any:
        return cls._decode(d)


class _Sum(IsData):
    """A sum type: ``fromDataClause`` (IsData/TH.hs:173) dispatches on the index.

    ``CONSTRUCTORS`` maps each splice index to its constructor class; an index
    not in the splice is ``Nothing`` (the ``finalCase``).
    """

    __slots__ = ()
    CONSTRUCTORS: ClassVar[Dict[int, Type[_Con]]] = {}

    @classmethod
    def _from_data(cls, d: PlutusData) -> Any:
        con = cls.CONSTRUCTORS.get(constr_index(d))
        if con is None:
            raise NoParse
        return con._decode(d)


def _register(base: Type[_Sum], *cons: Type[_Con]) -> None:
    base.CONSTRUCTORS = {c.CONSTR_INDEX: c for c in cons}


# --- the credential newtypes (Contexts.hs:86-157) ---------------------------------


@dataclass(frozen=True)
class ColdCommitteeCredential(IsData):
    """``newtype ColdCommitteeCredential = ColdCommitteeCredential V2.Credential`` (Contexts.hs:86).

    ``ToData``/``FromData`` derived through the newtype: the ``Credential``'s.
    """

    credential: Credential

    def to_data(self) -> PlutusData:
        return self.credential.to_data()

    @classmethod
    def _from_data(cls, d: PlutusData) -> "ColdCommitteeCredential":
        return cls(Credential._from_data(d))


@dataclass(frozen=True)
class HotCommitteeCredential(IsData):
    """``newtype HotCommitteeCredential = HotCommitteeCredential V2.Credential`` (Contexts.hs:110)."""

    credential: Credential

    def to_data(self) -> PlutusData:
        return self.credential.to_data()

    @classmethod
    def _from_data(cls, d: PlutusData) -> "HotCommitteeCredential":
        return cls(Credential._from_data(d))


@dataclass(frozen=True)
class DRepCredential(IsData):
    """``newtype DRepCredential = DRepCredential V2.Credential`` (Contexts.hs:134)."""

    credential: Credential

    def to_data(self) -> PlutusData:
        return self.credential.to_data()

    @classmethod
    def _from_data(cls, d: PlutusData) -> "DRepCredential":
        return cls(Credential._from_data(d))


# --- DRep (Contexts.hs:158, splice :633) -----------------------------------------


class DRep(_Sum):
    """``data DRep = DRep DRepCredential | DRepAlwaysAbstain | DRepAlwaysNoConfidence`` (Contexts.hs:158)."""

    __slots__ = ()
    HASKELL_TYPE = "DRep"


@dataclass(frozen=True)
class DRepWithCredential(DRep, _Con):
    """Haskell's ``DRep DRepCredential`` constructor: ``Constr 0 [cred]``."""

    drep_credential: DRepCredential
    HASKELL_CONSTRUCTOR = "DRep"
    CONSTR_INDEX = 0
    CODECS = (_is(DRepCredential),)


@dataclass(frozen=True)
class DRepAlwaysAbstain(DRep, _Con):
    """``DRepAlwaysAbstain``: ``Constr 1 []``."""

    HASKELL_CONSTRUCTOR = "DRepAlwaysAbstain"
    CONSTR_INDEX = 1


@dataclass(frozen=True)
class DRepAlwaysNoConfidence(DRep, _Con):
    """``DRepAlwaysNoConfidence``: ``Constr 2 []``."""

    HASKELL_CONSTRUCTOR = "DRepAlwaysNoConfidence"
    CONSTR_INDEX = 2


_register(DRep, DRepWithCredential, DRepAlwaysAbstain, DRepAlwaysNoConfidence)


# --- Delegatee (Contexts.hs:168, splice :642) ------------------------------------


class Delegatee(_Sum):
    """``data Delegatee = DelegStake PubKeyHash | DelegVote DRep | DelegStakeVote PubKeyHash DRep`` (Contexts.hs:168)."""

    __slots__ = ()
    HASKELL_TYPE = "Delegatee"


@dataclass(frozen=True)
class DelegStake(Delegatee, _Con):
    """``DelegStake V2.PubKeyHash`` (the pool id): ``Constr 0 [pkh]``."""

    pool: PubKeyHash
    HASKELL_CONSTRUCTOR = "DelegStake"
    CONSTR_INDEX = 0
    CODECS = (_is(PubKeyHash),)


@dataclass(frozen=True)
class DelegVote(Delegatee, _Con):
    """``DelegVote DRep``: ``Constr 1 [drep]``."""

    drep: DRep
    HASKELL_CONSTRUCTOR = "DelegVote"
    CONSTR_INDEX = 1
    CODECS = (_is(DRep),)


@dataclass(frozen=True)
class DelegStakeVote(Delegatee, _Con):
    """``DelegStakeVote V2.PubKeyHash DRep``: ``Constr 2 [pkh, drep]``."""

    pool: PubKeyHash
    drep: DRep
    HASKELL_CONSTRUCTOR = "DelegStakeVote"
    CONSTR_INDEX = 2
    CODECS = (_is(PubKeyHash), _is(DRep))


_register(Delegatee, DelegStake, DelegVote, DelegStakeVote)


# --- TxCert (Contexts.hs:178, splice :651) ---------------------------------------


class TxCert(_Sum):
    """``data TxCert`` (Contexts.hs:178): the eleven Conway certificates, indices 0-10."""

    __slots__ = ()
    HASKELL_TYPE = "TxCert"


_CRED = _is(Credential)
_LOVELACE = _is(Lovelace)


@dataclass(frozen=True)
class TxCertRegStaking(TxCert, _Con):
    """``TxCertRegStaking V2.Credential (Maybe V2.Lovelace)``: ``Constr 0``."""

    credential: Credential
    deposit: Optional[Lovelace]
    HASKELL_CONSTRUCTOR = "TxCertRegStaking"
    CONSTR_INDEX = 0
    CODECS = (_CRED, _maybe(_LOVELACE))


@dataclass(frozen=True)
class TxCertUnRegStaking(TxCert, _Con):
    """``TxCertUnRegStaking V2.Credential (Maybe V2.Lovelace)``: ``Constr 1``."""

    credential: Credential
    refund: Optional[Lovelace]
    HASKELL_CONSTRUCTOR = "TxCertUnRegStaking"
    CONSTR_INDEX = 1
    CODECS = (_CRED, _maybe(_LOVELACE))


@dataclass(frozen=True)
class TxCertDelegStaking(TxCert, _Con):
    """``TxCertDelegStaking V2.Credential Delegatee``: ``Constr 2``."""

    credential: Credential
    delegatee: Delegatee
    HASKELL_CONSTRUCTOR = "TxCertDelegStaking"
    CONSTR_INDEX = 2
    CODECS = (_CRED, _is(Delegatee))


@dataclass(frozen=True)
class TxCertRegDeleg(TxCert, _Con):
    """``TxCertRegDeleg V2.Credential Delegatee V2.Lovelace``: ``Constr 3``."""

    credential: Credential
    delegatee: Delegatee
    deposit: Lovelace
    HASKELL_CONSTRUCTOR = "TxCertRegDeleg"
    CONSTR_INDEX = 3
    CODECS = (_CRED, _is(Delegatee), _LOVELACE)


@dataclass(frozen=True)
class TxCertRegDRep(TxCert, _Con):
    """``TxCertRegDRep DRepCredential V2.Lovelace``: ``Constr 4``."""

    drep_credential: DRepCredential
    deposit: Lovelace
    HASKELL_CONSTRUCTOR = "TxCertRegDRep"
    CONSTR_INDEX = 4
    CODECS = (_is(DRepCredential), _LOVELACE)


@dataclass(frozen=True)
class TxCertUpdateDRep(TxCert, _Con):
    """``TxCertUpdateDRep DRepCredential``: ``Constr 5``."""

    drep_credential: DRepCredential
    HASKELL_CONSTRUCTOR = "TxCertUpdateDRep"
    CONSTR_INDEX = 5
    CODECS = (_is(DRepCredential),)


@dataclass(frozen=True)
class TxCertUnRegDRep(TxCert, _Con):
    """``TxCertUnRegDRep DRepCredential V2.Lovelace``: ``Constr 6``."""

    drep_credential: DRepCredential
    refund: Lovelace
    HASKELL_CONSTRUCTOR = "TxCertUnRegDRep"
    CONSTR_INDEX = 6
    CODECS = (_is(DRepCredential), _LOVELACE)


@dataclass(frozen=True)
class TxCertPoolRegister(TxCert, _Con):
    """``TxCertPoolRegister V2.PubKeyHash V2.PubKeyHash`` (pool id, pool VRF): ``Constr 7``."""

    pool_id: PubKeyHash
    pool_vrf: PubKeyHash
    HASKELL_CONSTRUCTOR = "TxCertPoolRegister"
    CONSTR_INDEX = 7
    CODECS = (_is(PubKeyHash), _is(PubKeyHash))


@dataclass(frozen=True)
class TxCertPoolRetire(TxCert, _Con):
    """``TxCertPoolRetire V2.PubKeyHash Integer`` (pool id, epoch): ``Constr 8``."""

    pool_id: PubKeyHash
    epoch: int
    HASKELL_CONSTRUCTOR = "TxCertPoolRetire"
    CONSTR_INDEX = 8
    CODECS = (_is(PubKeyHash), _INT)


@dataclass(frozen=True)
class TxCertAuthHotCommittee(TxCert, _Con):
    """``TxCertAuthHotCommittee ColdCommitteeCredential HotCommitteeCredential``: ``Constr 9``."""

    cold: ColdCommitteeCredential
    hot: HotCommitteeCredential
    HASKELL_CONSTRUCTOR = "TxCertAuthHotCommittee"
    CONSTR_INDEX = 9
    CODECS = (_is(ColdCommitteeCredential), _is(HotCommitteeCredential))


@dataclass(frozen=True)
class TxCertResignColdCommittee(TxCert, _Con):
    """``TxCertResignColdCommittee ColdCommitteeCredential``: ``Constr 10``."""

    cold: ColdCommitteeCredential
    HASKELL_CONSTRUCTOR = "TxCertResignColdCommittee"
    CONSTR_INDEX = 10
    CODECS = (_is(ColdCommitteeCredential),)


_register(
    TxCert,
    TxCertRegStaking,
    TxCertUnRegStaking,
    TxCertDelegStaking,
    TxCertRegDeleg,
    TxCertRegDRep,
    TxCertUpdateDRep,
    TxCertUnRegDRep,
    TxCertPoolRegister,
    TxCertPoolRetire,
    TxCertAuthHotCommittee,
    TxCertResignColdCommittee,
)


# --- Voter, Vote (Contexts.hs:211, :222; splices :668, :677) ----------------------


class Voter(_Sum):
    """``data Voter = CommitteeVoter HotCommitteeCredential | DRepVoter DRepCredential | StakePoolVoter PubKeyHash`` (Contexts.hs:211)."""

    __slots__ = ()
    HASKELL_TYPE = "Voter"


@dataclass(frozen=True)
class CommitteeVoter(Voter, _Con):
    """``CommitteeVoter HotCommitteeCredential``: ``Constr 0``."""

    hot: HotCommitteeCredential
    HASKELL_CONSTRUCTOR = "CommitteeVoter"
    CONSTR_INDEX = 0
    CODECS = (_is(HotCommitteeCredential),)


@dataclass(frozen=True)
class DRepVoter(Voter, _Con):
    """``DRepVoter DRepCredential``: ``Constr 1``."""

    drep_credential: DRepCredential
    HASKELL_CONSTRUCTOR = "DRepVoter"
    CONSTR_INDEX = 1
    CODECS = (_is(DRepCredential),)


@dataclass(frozen=True)
class StakePoolVoter(Voter, _Con):
    """``StakePoolVoter V2.PubKeyHash``: ``Constr 2``."""

    pool_id: PubKeyHash
    HASKELL_CONSTRUCTOR = "StakePoolVoter"
    CONSTR_INDEX = 2
    CODECS = (_is(PubKeyHash),)


_register(Voter, CommitteeVoter, DRepVoter, StakePoolVoter)


class Vote(_Sum):
    """``data Vote = VoteNo | VoteYes | Abstain`` (Contexts.hs:222); the anchor is omitted."""

    __slots__ = ()
    HASKELL_TYPE = "Vote"


@dataclass(frozen=True)
class VoteNo(Vote, _Con):
    """``VoteNo``: ``Constr 0 []``."""

    HASKELL_CONSTRUCTOR = "VoteNo"
    CONSTR_INDEX = 0


@dataclass(frozen=True)
class VoteYes(Vote, _Con):
    """``VoteYes``: ``Constr 1 []``."""

    HASKELL_CONSTRUCTOR = "VoteYes"
    CONSTR_INDEX = 1


@dataclass(frozen=True)
class Abstain(Vote, _Con):
    """``Abstain``: ``Constr 2 []``."""

    HASKELL_CONSTRUCTOR = "Abstain"
    CONSTR_INDEX = 2


_register(Vote, VoteNo, VoteYes, Abstain)


# --- the governance records (Contexts.hs:233-290; splices :686-695) ---------------


@dataclass(frozen=True)
class GovernanceActionId(_Con):
    """``data GovernanceActionId = GovernanceActionId {gaidTxId :: V3.TxId, gaidGovActionIx :: Integer}`` (Contexts.hs:233).

    ``Constr 0 [B txId, I ix]`` (Contexts.hs:686), over the V3 (bare) ``TxId``.
    """

    gaid_tx_id: TxId
    gaid_gov_action_ix: int
    HASKELL_TYPE = "GovernanceActionId"
    HASKELL_CONSTRUCTOR = "GovernanceActionId"
    CONSTR_INDEX = 0
    CODECS = (_is(TxId), _INT)


@dataclass(frozen=True)
class Committee(_Con):
    """``data Committee = Committee {committeeMembers :: Map ColdCommitteeCredential Integer, committeeQuorum :: Rational}`` (Contexts.hs:249).

    ``Constr 0 [members, quorum]`` (Contexts.hs:689). ``V3.TxInfo`` holds no
    ``Committee``; the type is exported and ported for completeness.
    """

    committee_members: "Map[ColdCommitteeCredential, int]"
    committee_quorum: Rational
    HASKELL_TYPE = "Committee"
    HASKELL_CONSTRUCTOR = "Committee"
    CONSTR_INDEX = 0
    CODECS = (_map(_is(ColdCommitteeCredential), _INT), _is(Rational))


@dataclass(frozen=True)
class Constitution(_Con):
    """``newtype Constitution = Constitution {constitutionScript :: Maybe V2.ScriptHash}`` (Contexts.hs:266).

    A newtype, but with a splice (Contexts.hs:692): ``Constr 0 [maybe
    scriptHash]``, not the bare ``Maybe``. The anchor is omitted.
    """

    constitution_script: Optional[ScriptHash]
    HASKELL_TYPE = "Constitution"
    HASKELL_CONSTRUCTOR = "Constitution"
    CONSTR_INDEX = 0
    CODECS = (_maybe(_is(ScriptHash)),)


@dataclass(frozen=True)
class ProtocolVersion(_Con):
    """``data ProtocolVersion = ProtocolVersion {pvMajor :: Integer, pvMinor :: Integer}`` (Contexts.hs:278).

    ``Constr 0 [I major, I minor]`` (Contexts.hs:695).
    """

    pv_major: int
    pv_minor: int
    HASKELL_TYPE = "ProtocolVersion"
    HASKELL_CONSTRUCTOR = "ProtocolVersion"
    CONSTR_INDEX = 0
    CODECS = (_INT, _INT)


@dataclass(frozen=True)
class ChangedParameters(IsData):
    """``newtype ChangedParameters = ChangedParameters {getChangedParameters :: BuiltinData}`` (Contexts.hs:321).

    ``ToData``/``FromData`` derived through the newtype, so those of
    ``BuiltinData`` (IsData/Class.hs:63-68): the ``Data`` itself, and every
    ``Data`` parses. The documented shape (a non-empty ``Map`` from
    parameter ids to values, Contexts.hs:298-319) is the ledger
    translation's invariant, not checked here or in Haskell.
    """

    get_changed_parameters: PlutusData

    def to_data(self) -> PlutusData:
        return self.get_changed_parameters

    @classmethod
    def _from_data(cls, d: PlutusData) -> "ChangedParameters":
        return cls(d)


# --- GovernanceAction (Contexts.hs:337, splice :699) -----------------------------


class GovernanceAction(_Sum):
    """``data GovernanceAction`` (Contexts.hs:337): the seven Conway governance actions, indices 0-6."""

    __slots__ = ()
    HASKELL_TYPE = "GovernanceAction"


_GAID = _maybe(_is(GovernanceActionId))
_MAYBE_SCRIPT = _maybe(_is(ScriptHash))
_COLD = _is(ColdCommitteeCredential)


@dataclass(frozen=True)
class ParameterChange(GovernanceAction, _Con):
    """``ParameterChange (Maybe GovernanceActionId) ChangedParameters (Maybe V2.ScriptHash)``: ``Constr 0``."""

    prev_action: Optional[GovernanceActionId]
    changed_parameters: ChangedParameters
    constitution_script: Optional[ScriptHash]
    HASKELL_CONSTRUCTOR = "ParameterChange"
    CONSTR_INDEX = 0
    CODECS = (_GAID, _is(ChangedParameters), _MAYBE_SCRIPT)


@dataclass(frozen=True)
class HardForkInitiation(GovernanceAction, _Con):
    """``HardForkInitiation (Maybe GovernanceActionId) ProtocolVersion``: ``Constr 1``."""

    prev_action: Optional[GovernanceActionId]
    protocol_version: ProtocolVersion
    HASKELL_CONSTRUCTOR = "HardForkInitiation"
    CONSTR_INDEX = 1
    CODECS = (_GAID, _is(ProtocolVersion))


@dataclass(frozen=True)
class TreasuryWithdrawals(GovernanceAction, _Con):
    """``TreasuryWithdrawals (Map V2.Credential V2.Lovelace) (Maybe V2.ScriptHash)``: ``Constr 2``."""

    withdrawals: "Map[Credential, Lovelace]"
    constitution_script: Optional[ScriptHash]
    HASKELL_CONSTRUCTOR = "TreasuryWithdrawals"
    CONSTR_INDEX = 2
    CODECS = (_map(_CRED, _LOVELACE), _MAYBE_SCRIPT)


@dataclass(frozen=True)
class NoConfidence(GovernanceAction, _Con):
    """``NoConfidence (Maybe GovernanceActionId)``: ``Constr 3``."""

    prev_action: Optional[GovernanceActionId]
    HASKELL_CONSTRUCTOR = "NoConfidence"
    CONSTR_INDEX = 3
    CODECS = (_GAID,)


@dataclass(frozen=True)
class UpdateCommittee(GovernanceAction, _Con):
    """``UpdateCommittee (Maybe GovernanceActionId) [ColdCommitteeCredential] (Map ColdCommitteeCredential Integer) Rational``: ``Constr 4``.

    Fields: members to remove, members to add with their expiry epoch, the new quorum.
    """

    prev_action: Optional[GovernanceActionId]
    removed: Tuple[ColdCommitteeCredential, ...]
    added: "Map[ColdCommitteeCredential, int]"
    quorum: Rational
    HASKELL_CONSTRUCTOR = "UpdateCommittee"
    CONSTR_INDEX = 4
    CODECS = (_GAID, _list(_COLD), _map(_COLD, _INT), _is(Rational))

    def __post_init__(self) -> None:
        object.__setattr__(self, "removed", tuple(self.removed))


@dataclass(frozen=True)
class NewConstitution(GovernanceAction, _Con):
    """``NewConstitution (Maybe GovernanceActionId) Constitution``: ``Constr 5``."""

    prev_action: Optional[GovernanceActionId]
    constitution: Constitution
    HASKELL_CONSTRUCTOR = "NewConstitution"
    CONSTR_INDEX = 5
    CODECS = (_GAID, _is(Constitution))


@dataclass(frozen=True)
class InfoAction(GovernanceAction, _Con):
    """``InfoAction``: ``Constr 6 []``."""

    HASKELL_CONSTRUCTOR = "InfoAction"
    CONSTR_INDEX = 6


_register(
    GovernanceAction,
    ParameterChange,
    HardForkInitiation,
    TreasuryWithdrawals,
    NoConfidence,
    UpdateCommittee,
    NewConstitution,
    InfoAction,
)


@dataclass(frozen=True)
class ProposalProcedure(_Con):
    """``data ProposalProcedure = ProposalProcedure {ppDeposit :: Lovelace, ppReturnAddr :: Credential, ppGovernanceAction}`` (Contexts.hs:367).

    ``Constr 0 [I deposit, credential, action]`` (Contexts.hs:712). The anchor is omitted.
    """

    pp_deposit: Lovelace
    pp_return_addr: Credential
    pp_governance_action: GovernanceAction
    HASKELL_TYPE = "ProposalProcedure"
    HASKELL_CONSTRUCTOR = "ProposalProcedure"
    CONSTR_INDEX = 0
    CODECS = (_LOVELACE, _CRED, _is(GovernanceAction))


# --- ScriptPurpose, ScriptInfo (Contexts.hs:386, :404; splices :715, :727) --------


class ScriptPurpose(_Sum):
    """``data ScriptPurpose`` (Contexts.hs:386): the keys of ``txInfoRedeemers``, indices 0-5."""

    __slots__ = ()
    HASKELL_TYPE = "ScriptPurpose"


_TXCERT = _is(TxCert)
_PROPOSAL = _is(ProposalProcedure)


@dataclass(frozen=True)
class Minting(ScriptPurpose, _Con):
    """``Minting V2.CurrencySymbol``: ``Constr 0``."""

    currency_symbol: CurrencySymbol
    HASKELL_CONSTRUCTOR = "Minting"
    CONSTR_INDEX = 0
    CODECS = (_is(CurrencySymbol),)


@dataclass(frozen=True)
class Spending(ScriptPurpose, _Con):
    """``Spending V3.TxOutRef``: ``Constr 1``."""

    tx_out_ref: TxOutRef
    HASKELL_CONSTRUCTOR = "Spending"
    CONSTR_INDEX = 1
    CODECS = (_is(TxOutRef),)


@dataclass(frozen=True)
class Rewarding(ScriptPurpose, _Con):
    """``Rewarding V2.Credential``: ``Constr 2`` (a ``Credential``, not V1's ``StakingCredential``)."""

    credential: Credential
    HASKELL_CONSTRUCTOR = "Rewarding"
    CONSTR_INDEX = 2
    CODECS = (_CRED,)


@dataclass(frozen=True)
class Certifying(ScriptPurpose, _Con):
    """``Certifying Integer TxCert`` (0-based index in ``txInfoTxCerts``): ``Constr 3``."""

    index: int
    tx_cert: TxCert
    HASKELL_CONSTRUCTOR = "Certifying"
    CONSTR_INDEX = 3
    CODECS = (_INT, _TXCERT)


@dataclass(frozen=True)
class Voting(ScriptPurpose, _Con):
    """``Voting Voter``: ``Constr 4``."""

    voter: Voter
    HASKELL_CONSTRUCTOR = "Voting"
    CONSTR_INDEX = 4
    CODECS = (_is(Voter),)


@dataclass(frozen=True)
class Proposing(ScriptPurpose, _Con):
    """``Proposing Integer ProposalProcedure`` (0-based index in ``txInfoProposalProcedures``): ``Constr 5``."""

    index: int
    proposal_procedure: ProposalProcedure
    HASKELL_CONSTRUCTOR = "Proposing"
    CONSTR_INDEX = 5
    CODECS = (_INT, _PROPOSAL)


_register(ScriptPurpose, Minting, Spending, Rewarding, Certifying, Voting, Proposing)


class ScriptInfo(_Sum):
    """``data ScriptInfo`` (Contexts.hs:404): ``ScriptPurpose`` with the optional datum for spending."""

    __slots__ = ()
    HASKELL_TYPE = "ScriptInfo"


@dataclass(frozen=True)
class MintingScript(ScriptInfo, _Con):
    """``MintingScript V2.CurrencySymbol``: ``Constr 0``."""

    currency_symbol: CurrencySymbol
    HASKELL_CONSTRUCTOR = "MintingScript"
    CONSTR_INDEX = 0
    CODECS = (_is(CurrencySymbol),)


@dataclass(frozen=True)
class SpendingScript(ScriptInfo, _Con):
    """``SpendingScript V3.TxOutRef (Maybe V2.Datum)``: ``Constr 1 [ref, maybe datum]``."""

    tx_out_ref: TxOutRef
    datum: Optional[Datum]
    HASKELL_CONSTRUCTOR = "SpendingScript"
    CONSTR_INDEX = 1
    CODECS = (_is(TxOutRef), _maybe(_is(Datum)))


@dataclass(frozen=True)
class RewardingScript(ScriptInfo, _Con):
    """``RewardingScript V2.Credential``: ``Constr 2``."""

    credential: Credential
    HASKELL_CONSTRUCTOR = "RewardingScript"
    CONSTR_INDEX = 2
    CODECS = (_CRED,)


@dataclass(frozen=True)
class CertifyingScript(ScriptInfo, _Con):
    """``CertifyingScript Integer TxCert``: ``Constr 3``."""

    index: int
    tx_cert: TxCert
    HASKELL_CONSTRUCTOR = "CertifyingScript"
    CONSTR_INDEX = 3
    CODECS = (_INT, _TXCERT)


@dataclass(frozen=True)
class VotingScript(ScriptInfo, _Con):
    """``VotingScript Voter``: ``Constr 4``."""

    voter: Voter
    HASKELL_CONSTRUCTOR = "VotingScript"
    CONSTR_INDEX = 4
    CODECS = (_is(Voter),)


@dataclass(frozen=True)
class ProposingScript(ScriptInfo, _Con):
    """``ProposingScript Integer ProposalProcedure``: ``Constr 5``."""

    index: int
    proposal_procedure: ProposalProcedure
    HASKELL_CONSTRUCTOR = "ProposingScript"
    CONSTR_INDEX = 5
    CODECS = (_INT, _PROPOSAL)


_register(
    ScriptInfo,
    MintingScript,
    SpendingScript,
    RewardingScript,
    CertifyingScript,
    VotingScript,
    ProposingScript,
)


# --- TxInInfo, TxInfo, ScriptContext (Contexts.hs:422-497; splices :742-748) -----


@dataclass(frozen=True)
class TxInInfo(_Con):
    """V3 ``data TxInInfo = TxInInfo {txInInfoOutRef :: V3.TxOutRef, txInInfoResolved :: V2.TxOut}`` (Contexts.hs:422).

    ``Constr 0 [ref, txOut]`` (Contexts.hs:742), over the V3 ``TxOutRef``.
    """

    tx_in_info_out_ref: TxOutRef
    tx_in_info_resolved: TxOut
    HASKELL_TYPE = "TxInInfo"
    HASKELL_CONSTRUCTOR = "TxInInfo"
    CONSTR_INDEX = 0
    CODECS = (_is(TxOutRef), _is(TxOut))


_TX_IN_INFOS = _list(_is(TxInInfo))


@dataclass(frozen=True)
class TxInfo(_Con):
    """The V3 ``data TxInfo`` (Contexts.hs:436): ``Constr 0`` with these sixteen fields, in order (Contexts.hs:745)."""

    tx_info_inputs: Tuple[TxInInfo, ...]
    tx_info_reference_inputs: Tuple[TxInInfo, ...]
    tx_info_outputs: Tuple[TxOut, ...]
    tx_info_fee: Lovelace
    tx_info_mint: MintValue
    tx_info_tx_certs: Tuple[TxCert, ...]
    tx_info_wdrl: "Map[Credential, Lovelace]"
    tx_info_valid_range: "Interval[POSIXTime]"
    tx_info_signatories: Tuple[PubKeyHash, ...]
    tx_info_redeemers: "Map[ScriptPurpose, Redeemer]"
    tx_info_data: "Map[DatumHash, Datum]"
    tx_info_id: TxId
    tx_info_votes: "Map[Voter, Map[GovernanceActionId, Vote]]"
    tx_info_proposal_procedures: Tuple[ProposalProcedure, ...]
    tx_info_current_treasury_amount: Optional[Lovelace]
    tx_info_treasury_donation: Optional[Lovelace]
    HASKELL_TYPE = "TxInfo"
    HASKELL_CONSTRUCTOR = "TxInfo"
    CONSTR_INDEX = 0
    CODECS = (
        _TX_IN_INFOS,
        _TX_IN_INFOS,
        _list(_is(TxOut)),
        _LOVELACE,
        _is(MintValue),
        _list(_TXCERT),
        _map(_CRED, _LOVELACE),
        (lambda r: r.to_data(), lambda d: Interval._from_data(d, POSIXTime._from_data)),
        _list(_is(PubKeyHash)),
        _map(_is(ScriptPurpose), _is(Redeemer)),
        _map(_is(DatumHash), _is(Datum)),
        _is(TxId),
        _map(_is(Voter), _map(_is(GovernanceActionId), _is(Vote))),
        _list(_PROPOSAL),
        _maybe(_LOVELACE),
        _maybe(_LOVELACE),
    )

    def __post_init__(self) -> None:
        for name in (
            "tx_info_inputs",
            "tx_info_reference_inputs",
            "tx_info_outputs",
            "tx_info_tx_certs",
            "tx_info_signatories",
            "tx_info_proposal_procedures",
        ):
            object.__setattr__(self, name, tuple(getattr(self, name)))


@dataclass(frozen=True)
class ScriptContext(_Con):
    """V3 ``data ScriptContext = ScriptContext {scriptContextTxInfo, scriptContextRedeemer, scriptContextScriptInfo}`` (Contexts.hs:485).

    ``Constr 0 [txInfo, redeemer, scriptInfo]`` (Contexts.hs:748). A V3 script
    is applied to this ``Data`` alone.
    """

    script_context_tx_info: TxInfo
    script_context_redeemer: Redeemer
    script_context_script_info: ScriptInfo
    HASKELL_TYPE = "ScriptContext"
    HASKELL_CONSTRUCTOR = "ScriptContext"
    CONSTR_INDEX = 0
    CODECS = (_is(TxInfo), _is(Redeemer), _is(ScriptInfo))
