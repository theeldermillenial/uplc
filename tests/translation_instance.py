"""Read cardano-ledger's ``translations.cbor`` goldens into ``uplc.ledger_api`` V1/V2/V3 types.

The goldens (``eras/{babbage,conway}/impl/golden/translations.cbor`` of
cardano-ledger at ``8af7a3a``, copied under ``tests/cardano_ledger_sources/``)
are a CBOR list of ``TranslationInstance`` records
(``eras/alonzo/impl/testlib/Test/Cardano/Ledger/Alonzo/Translation/TranslationInstance.hs``):
``encodeListLen 6 <> pp <> language <> utxo <> tx <> purpose <> result``
(TranslationInstance.hs, ``EncCBOR (TranslationInstance era)``). This module
skips the first five fields and decodes ``tiResult :: VersionedTxInfo``.

``VersionedTxInfo`` and every plutus-ledger-api type inside it are encoded
with ``Codec.Serialise``'s **Generic** instances (the empty ``instance
Cborg.Serialise PV1.TxInfo`` lines of TranslationInstance.hs), not with
``ToData``. Generic ``Serialise`` writes a constructor as
``encodeListLen (arity + 1) <> encodeWord conIndex <> fields``, where
``conIndex`` is the **declaration order** of the constructor. The
non-generic pieces are serialise's own instances: lists (definite or
indefinite), ``Maybe`` (``[]`` / ``[x]``), pairs (``[a, b]``), ``Integer``,
``Bool``, ``ByteString``, and ``Datum``/``Redeemer``/``BuiltinData``, which
are the plutus-core ``Data`` encoding itself
(``PlutusLedgerApi.V1.Scripts`` Note [Serialise instances for Datum and
Redeemer]).

The decoder is strict: every constructor must have exactly the expected
arity and a known index, so any field added, dropped or reordered relative
to the Python types fails. That is what proves the Python field order and
shapes against Haskell's own ``TxInfo`` values.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from uplc.data_codec import decode_data_at
from uplc.ledger_api import ratio, v1, v2, v3
from uplc.ledger_api.assoc_map import Map

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "cardano_ledger_sources" / "8af7a3a"
GOLDENS = {
    era: LEDGER / "eras" / era / "impl" / "golden" / "translations.cbor"
    for era in ("babbage", "conway")
}


class GenericDecodeError(ValueError):
    pass


class _R:
    """The cborg primitives the generic decoder needs, over a byte buffer."""

    def __init__(self, buf: bytes, pos: int = 0) -> None:
        self.buf = buf
        self.pos = pos

    def fail(self, msg: str) -> GenericDecodeError:
        return GenericDecodeError(f"{msg} at offset {self.pos}")

    def _head(self) -> Tuple[int, int, Optional[int]]:
        """(major, info, argument); argument is None for indefinite (info 31)."""
        if self.pos >= len(self.buf):
            raise self.fail("unexpected end of input")
        ib = self.buf[self.pos]
        self.pos += 1
        major, info = ib >> 5, ib & 0x1F
        if info < 24:
            return major, info, info
        if info in (24, 25, 26, 27):
            n = 1 << (info - 24)
            if self.pos + n > len(self.buf):
                raise self.fail("truncated head")
            arg = int.from_bytes(self.buf[self.pos : self.pos + n], "big")
            self.pos += n
            return major, info, arg
        if info == 31:
            return major, info, None
        raise self.fail(f"reserved additional info {info}")

    def peek(self) -> int:
        if self.pos >= len(self.buf):
            raise self.fail("unexpected end of input")
        return self.buf[self.pos]

    def list_len(self) -> Optional[int]:
        major, _, arg = self._head()
        if major != 4:
            raise self.fail(f"expected a list, got major type {major}")
        return arg

    def word(self) -> int:
        major, _, arg = self._head()
        if major != 0 or arg is None:
            raise self.fail("expected a word")
        return arg

    def integer(self) -> int:
        """serialise's ``decodeInteger``: major 0/1, or bignum tags 2/3."""
        major, _, arg = self._head()
        if major == 0 and arg is not None:
            return arg
        if major == 1 and arg is not None:
            return -1 - arg
        if major == 6 and arg in (2, 3):
            b = self.bytes_()
            n = int.from_bytes(b, "big")
            return n if arg == 2 else -1 - n
        raise self.fail("expected an integer")

    def bytes_(self) -> bytes:
        major, _, arg = self._head()
        if major != 2 or arg is None:
            raise self.fail("expected a definite bytestring")
        if self.pos + arg > len(self.buf):
            raise self.fail("truncated bytestring")
        b = self.buf[self.pos : self.pos + arg]
        self.pos += arg
        return bytes(b)

    def bool_(self) -> bool:
        ib = self.buf[self.pos] if self.pos < len(self.buf) else None
        if ib == 0xF4 or ib == 0xF5:
            self.pos += 1
            return ib == 0xF5
        raise self.fail("expected a bool")

    def data(self):
        d, end = decode_data_at(self.buf, self.pos)
        self.pos = end
        return d

    def skip(self) -> None:
        """Skip one complete CBOR item (any type)."""
        major, info, arg = self._head()
        if major in (0, 1):
            return
        if major in (2, 3):
            if arg is None:
                while self.peek() != 0xFF:
                    self.skip()
                self.pos += 1
            else:
                self.pos += arg
            return
        if major in (4, 5):
            per = 2 if major == 5 else 1
            if arg is None:
                while self.peek() != 0xFF:
                    self.skip()
                self.pos += 1
            else:
                for _ in range(arg * per):
                    self.skip()
            return
        if major == 6:
            self.skip()
            return
        # major 7: simple values and floats carry no further items.
        return

    # --- serialise's container instances ------------------------------------

    def seq(self, item: Callable[["_R"], object]) -> tuple:
        """``decodeList``: definite or indefinite."""
        n = self.list_len()
        out: List[object] = []
        if n is None:
            while self.peek() != 0xFF:
                out.append(item(self))
            self.pos += 1
        else:
            for _ in range(n):
                out.append(item(self))
        return tuple(out)

    def maybe(self, item: Callable[["_R"], object]):
        n = self.list_len()
        if n == 0:
            return None
        if n == 1:
            return item(self)
        raise self.fail(f"Maybe with list length {n}")

    def pair(self, a: Callable[["_R"], object], b: Callable[["_R"], object]):
        if self.list_len() != 2:
            raise self.fail("expected a pair")
        return a(self), b(self)

    def con(self, arities: dict) -> int:
        """Generic ``Serialise``: ``[arity + 1, conIndex, ...]``; returns conIndex."""
        n = self.list_len()
        idx = self.word()
        if idx not in arities:
            raise self.fail(f"unknown constructor index {idx}")
        if n != arities[idx] + 1:
            raise self.fail(
                f"constructor {idx}: list length {n}, expected {arities[idx] + 1}"
            )
        return idx


# --- the V1 types ------------------------------------------------------------------


def _newtype_bytes(r: _R) -> bytes:
    r.con({0: 1})
    return r.bytes_()


def pub_key_hash(r: _R) -> v1.PubKeyHash:
    return v1.PubKeyHash(_newtype_bytes(r))


def script_hash(r: _R) -> v1.ScriptHash:
    return v1.ScriptHash(_newtype_bytes(r))


def datum_hash(r: _R) -> v1.DatumHash:
    return v1.DatumHash(_newtype_bytes(r))


def credential(r: _R) -> v1.Credential:
    i = r.con({0: 1, 1: 1})
    return (
        v1.PubKeyCredential(pub_key_hash(r))
        if i == 0
        else v1.ScriptCredential(script_hash(r))
    )


def staking_credential(r: _R) -> v1.StakingCredential:
    i = r.con({0: 1, 1: 3})
    if i == 0:
        return v1.StakingHash(credential(r))
    return v1.StakingPtr(r.integer(), r.integer(), r.integer())


def address(r: _R) -> v1.Address:
    r.con({0: 2})
    return v1.Address(credential(r), r.maybe(staking_credential))


def assoc_map(r: _R, k: Callable, v: Callable) -> Map:
    r.con({0: 1})
    return Map(r.seq(lambda rr: rr.pair(k, v)))


def value(r: _R) -> v1.Value:
    r.con({0: 1})

    def cs(rr: _R) -> v1.CurrencySymbol:
        return v1.CurrencySymbol(_newtype_bytes(rr))

    def tn(rr: _R) -> v1.TokenName:
        return v1.TokenName(_newtype_bytes(rr))

    return v1.Value(
        assoc_map(r, cs, lambda rr: assoc_map(rr, tn, lambda r3: r3.integer()))
    )


def posix_time(r: _R) -> v1.POSIXTime:
    r.con({0: 1})
    return v1.POSIXTime(r.integer())


def extended(r: _R, a: Callable) -> v1.Extended:
    i = r.con({0: 0, 1: 1, 2: 0})
    if i == 0:
        return v1.NegInf()
    if i == 1:
        return v1.Finite(a(r))
    return v1.PosInf()


def interval(r: _R) -> v1.Interval:
    r.con({0: 2})
    r.con({0: 2})
    lo = v1.LowerBound(extended(r, posix_time), r.bool_())
    r.con({0: 2})
    hi = v1.UpperBound(extended(r, posix_time), r.bool_())
    return v1.Interval(lo, hi)


def tx_id(r: _R) -> v1.TxId:
    return v1.TxId(_newtype_bytes(r))


def tx_out_ref(r: _R) -> v1.TxOutRef:
    r.con({0: 2})
    return v1.TxOutRef(tx_id(r), r.integer())


def tx_out_v1(r: _R) -> v1.TxOut:
    r.con({0: 3})
    return v1.TxOut(address(r), value(r), r.maybe(datum_hash))


def tx_in_info_v1(r: _R) -> v1.TxInInfo:
    r.con({0: 2})
    return v1.TxInInfo(tx_out_ref(r), tx_out_v1(r))


def dcert(r: _R) -> v1.DCert:
    i = r.con({0: 1, 1: 1, 2: 2, 3: 2, 4: 2, 5: 0, 6: 0})
    if i == 0:
        return v1.DCertDelegRegKey(staking_credential(r))
    if i == 1:
        return v1.DCertDelegDeRegKey(staking_credential(r))
    if i == 2:
        return v1.DCertDelegDelegate(staking_credential(r), pub_key_hash(r))
    if i == 3:
        return v1.DCertPoolRegister(pub_key_hash(r), pub_key_hash(r))
    if i == 4:
        return v1.DCertPoolRetire(pub_key_hash(r), r.integer())
    if i == 5:
        return v1.DCertGenesis()
    return v1.DCertMir()


def script_purpose(r: _R) -> v1.ScriptPurpose:
    i = r.con({0: 1, 1: 1, 2: 1, 3: 1})
    if i == 0:
        return v1.Minting(v1.CurrencySymbol(_newtype_bytes(r)))
    if i == 1:
        return v1.Spending(tx_out_ref(r))
    if i == 2:
        return v1.Rewarding(staking_credential(r))
    return v1.Certifying(dcert(r))


def tx_info_v1(r: _R) -> v1.TxInfo:
    r.con({0: 10})
    return v1.TxInfo(
        r.seq(tx_in_info_v1),
        r.seq(tx_out_v1),
        value(r),
        value(r),
        r.seq(dcert),
        r.seq(lambda rr: rr.pair(staking_credential, lambda r3: r3.integer())),
        interval(r),
        r.seq(pub_key_hash),
        r.seq(lambda rr: rr.pair(datum_hash, lambda r3: v1.Datum(r3.data()))),
        tx_id(r),
    )


# --- the V2 types ------------------------------------------------------------------


def output_datum(r: _R) -> v2.OutputDatum:
    i = r.con({0: 0, 1: 1, 2: 1})
    if i == 0:
        return v2.NoOutputDatum()
    if i == 1:
        return v2.OutputDatumHash(datum_hash(r))
    return v2.OutputDatumInline(v1.Datum(r.data()))


def tx_out_v2(r: _R) -> v2.TxOut:
    r.con({0: 4})
    return v2.TxOut(address(r), value(r), output_datum(r), r.maybe(script_hash))


def tx_in_info_v2(r: _R) -> v2.TxInInfo:
    r.con({0: 2})
    return v2.TxInInfo(tx_out_ref(r), tx_out_v2(r))


def tx_info_v2(r: _R) -> v2.TxInfo:
    r.con({0: 12})
    return v2.TxInfo(
        r.seq(tx_in_info_v2),
        r.seq(tx_in_info_v2),
        r.seq(tx_out_v2),
        value(r),
        value(r),
        r.seq(dcert),
        assoc_map(r, staking_credential, lambda rr: rr.integer()),
        interval(r),
        r.seq(pub_key_hash),
        assoc_map(r, script_purpose, lambda rr: v1.Redeemer(rr.data())),
        assoc_map(r, datum_hash, lambda rr: v1.Datum(rr.data())),
        tx_id(r),
    )


# --- the V3 types ------------------------------------------------------------------
#
# Generic ``Serialise`` of the PlutusLedgerApi.V3 types (the ``instance
# Cborg.Serialise PV3.*`` lines of TranslationInstance.hs). Every
# constructor index is the declaration order in V3/Contexts.hs, which for
# these types equals the ``makeIsDataSchemaIndexed`` index. Newtypes
# (``Lovelace``, ``MintValue``, the V3 ``TxId``, the committee and DRep
# credentials, ``ChangedParameters``, ``BuiltinData``) are generic
# one-field constructors too: ``[2, 0, payload]``.


def lovelace(r: _R) -> v1.Lovelace:
    r.con({0: 1})
    return v1.Lovelace(r.integer())


def tx_id_v3(r: _R) -> v3.TxId:
    return v3.TxId(_newtype_bytes(r))


def tx_out_ref_v3(r: _R) -> v3.TxOutRef:
    r.con({0: 2})
    return v3.TxOutRef(tx_id_v3(r), r.integer())


def tx_in_info_v3(r: _R) -> v3.TxInInfo:
    r.con({0: 2})
    return v3.TxInInfo(tx_out_ref_v3(r), tx_out_v2(r))


def mint_value(r: _R) -> v3.MintValue:
    r.con({0: 1})

    def cs(rr: _R) -> v1.CurrencySymbol:
        return v1.CurrencySymbol(_newtype_bytes(rr))

    def tn(rr: _R) -> v1.TokenName:
        return v1.TokenName(_newtype_bytes(rr))

    return v3.MintValue(
        assoc_map(r, cs, lambda rr: assoc_map(rr, tn, lambda r3: r3.integer()))
    )


def rational(r: _R) -> ratio.Rational:
    r.con({0: 2})
    return ratio.Rational(r.integer(), r.integer())


def _cred_newtype(r: _R, t):
    r.con({0: 1})
    return t(credential(r))


def cold(r: _R) -> v3.ColdCommitteeCredential:
    return _cred_newtype(r, v3.ColdCommitteeCredential)


def hot(r: _R) -> v3.HotCommitteeCredential:
    return _cred_newtype(r, v3.HotCommitteeCredential)


def drep_credential(r: _R) -> v3.DRepCredential:
    return _cred_newtype(r, v3.DRepCredential)


def drep(r: _R) -> v3.DRep:
    i = r.con({0: 1, 1: 0, 2: 0})
    if i == 0:
        return v3.DRepWithCredential(drep_credential(r))
    return v3.DRepAlwaysAbstain() if i == 1 else v3.DRepAlwaysNoConfidence()


def delegatee(r: _R) -> v3.Delegatee:
    i = r.con({0: 1, 1: 1, 2: 2})
    if i == 0:
        return v3.DelegStake(pub_key_hash(r))
    if i == 1:
        return v3.DelegVote(drep(r))
    return v3.DelegStakeVote(pub_key_hash(r), drep(r))


def tx_cert(r: _R) -> v3.TxCert:
    i = r.con({0: 2, 1: 2, 2: 2, 3: 3, 4: 2, 5: 1, 6: 2, 7: 2, 8: 2, 9: 2, 10: 1})
    if i == 0:
        return v3.TxCertRegStaking(credential(r), r.maybe(lovelace))
    if i == 1:
        return v3.TxCertUnRegStaking(credential(r), r.maybe(lovelace))
    if i == 2:
        return v3.TxCertDelegStaking(credential(r), delegatee(r))
    if i == 3:
        return v3.TxCertRegDeleg(credential(r), delegatee(r), lovelace(r))
    if i == 4:
        return v3.TxCertRegDRep(drep_credential(r), lovelace(r))
    if i == 5:
        return v3.TxCertUpdateDRep(drep_credential(r))
    if i == 6:
        return v3.TxCertUnRegDRep(drep_credential(r), lovelace(r))
    if i == 7:
        return v3.TxCertPoolRegister(pub_key_hash(r), pub_key_hash(r))
    if i == 8:
        return v3.TxCertPoolRetire(pub_key_hash(r), r.integer())
    if i == 9:
        return v3.TxCertAuthHotCommittee(cold(r), hot(r))
    return v3.TxCertResignColdCommittee(cold(r))


def voter(r: _R) -> v3.Voter:
    i = r.con({0: 1, 1: 1, 2: 1})
    if i == 0:
        return v3.CommitteeVoter(hot(r))
    if i == 1:
        return v3.DRepVoter(drep_credential(r))
    return v3.StakePoolVoter(pub_key_hash(r))


def vote(r: _R) -> v3.Vote:
    i = r.con({0: 0, 1: 0, 2: 0})
    return (v3.VoteNo(), v3.VoteYes(), v3.Abstain())[i]


def gov_action_id(r: _R) -> v3.GovernanceActionId:
    r.con({0: 2})
    return v3.GovernanceActionId(tx_id_v3(r), r.integer())


def constitution(r: _R) -> v3.Constitution:
    r.con({0: 1})
    return v3.Constitution(r.maybe(script_hash))


def protocol_version(r: _R) -> v3.ProtocolVersion:
    r.con({0: 2})
    return v3.ProtocolVersion(r.integer(), r.integer())


def changed_parameters(r: _R) -> v3.ChangedParameters:
    r.con({0: 1})  # newtype ChangedParameters
    r.con({0: 1})  # data BuiltinData = BuiltinData Data (generic instance)
    return v3.ChangedParameters(r.data())


def governance_action(r: _R) -> v3.GovernanceAction:
    i = r.con({0: 3, 1: 2, 2: 2, 3: 1, 4: 4, 5: 2, 6: 0})
    if i == 0:
        return v3.ParameterChange(
            r.maybe(gov_action_id), changed_parameters(r), r.maybe(script_hash)
        )
    if i == 1:
        return v3.HardForkInitiation(r.maybe(gov_action_id), protocol_version(r))
    if i == 2:
        return v3.TreasuryWithdrawals(
            assoc_map(r, credential, lovelace), r.maybe(script_hash)
        )
    if i == 3:
        return v3.NoConfidence(r.maybe(gov_action_id))
    if i == 4:
        return v3.UpdateCommittee(
            r.maybe(gov_action_id),
            r.seq(cold),
            assoc_map(r, cold, lambda rr: rr.integer()),
            rational(r),
        )
    if i == 5:
        return v3.NewConstitution(r.maybe(gov_action_id), constitution(r))
    return v3.InfoAction()


def proposal_procedure(r: _R) -> v3.ProposalProcedure:
    r.con({0: 3})
    return v3.ProposalProcedure(lovelace(r), credential(r), governance_action(r))


def script_purpose_v3(r: _R) -> v3.ScriptPurpose:
    i = r.con({0: 1, 1: 1, 2: 1, 3: 2, 4: 1, 5: 2})
    if i == 0:
        return v3.Minting(v1.CurrencySymbol(_newtype_bytes(r)))
    if i == 1:
        return v3.Spending(tx_out_ref_v3(r))
    if i == 2:
        return v3.Rewarding(credential(r))
    if i == 3:
        return v3.Certifying(r.integer(), tx_cert(r))
    if i == 4:
        return v3.Voting(voter(r))
    return v3.Proposing(r.integer(), proposal_procedure(r))


def tx_info_v3(r: _R) -> v3.TxInfo:
    r.con({0: 16})
    return v3.TxInfo(
        r.seq(tx_in_info_v3),
        r.seq(tx_in_info_v3),
        r.seq(tx_out_v2),
        lovelace(r),
        mint_value(r),
        r.seq(tx_cert),
        assoc_map(r, credential, lovelace),
        interval(r),
        r.seq(pub_key_hash),
        assoc_map(r, script_purpose_v3, lambda rr: v1.Redeemer(rr.data())),
        assoc_map(r, datum_hash, lambda rr: v1.Datum(rr.data())),
        tx_id_v3(r),
        assoc_map(r, voter, lambda rr: assoc_map(rr, gov_action_id, vote)),
        r.seq(proposal_procedure),
        r.maybe(lovelace),
        r.maybe(lovelace),
    )


# --- the golden files --------------------------------------------------------------

#: ``data VersionedTxInfo = TxInfoPV1 | TxInfoPV2 | TxInfoPV3 | TxInfoPV4``
#: (TranslationInstance.hs), generic constructor indices 0..3.
VERSIONS = ("PV1", "PV2", "PV3", "PV4")


@dataclass(frozen=True)
class Instance:
    era: str
    index: int
    version: str
    #: The ``tiResult`` bytes (``Serialise VersionedTxInfo``), the oracle request.
    result_bytes: bytes
    #: The decoded ``TxInfo``; ``None`` for PV4 (PlutusV4 is not ported).
    tx_info: object


def read_golden(era: str) -> List[Instance]:
    """Every ``TranslationInstance`` of ``era``'s golden; V1/V2/V3 results decoded strictly."""
    buf = GOLDENS[era].read_bytes()
    r = _R(buf)
    n = r.list_len()
    out: List[Instance] = []
    i = 0
    while (r.peek() != 0xFF) if n is None else (i < n):
        if r.list_len() != 6:
            raise r.fail("TranslationInstance is not a 6-element list")
        for _ in range(5):
            r.skip()
        start = r.pos
        v = r.con({0: 1, 1: 1, 2: 1, 3: 1})
        if v == 0:
            info: object = tx_info_v1(r)
        elif v == 1:
            info = tx_info_v2(r)
        elif v == 2:
            info = tx_info_v3(r)
        else:
            info = None
            r.skip()
        out.append(Instance(era, i, VERSIONS[v], bytes(buf[start : r.pos]), info))
        i += 1
    if n is None:
        r.pos += 1
    if r.pos != len(buf):
        raise r.fail("trailing bytes after the instance list")
    return out
