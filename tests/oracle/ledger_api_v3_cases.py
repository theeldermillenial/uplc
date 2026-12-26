"""The requests ``record_ledger_api_v3.py`` sends to the ledger oracle.

Every request is ``plutus.ledger_api_from_data``: a ``Data`` value and the
ledger-API type to parse it as; the oracle answers whether ``fromBuiltinData``
gives ``Just`` and, if so, ``serialiseData (toBuiltinData parsed)``. The
``toData`` side of V3 (``plutus.tx_info_to_data`` on the 26 Conway PV3
``tiResult``\\ s) is already in ``ledger_api_v1v2_1.71.0.0.golden.json``,
recorded from the same oracle image, and is not sent again.

The oracle's ``from_data`` op knows ``V3.ScriptContext`` but not
``V3.TxInfo``, so every V3 ``FromData`` verdict here is taken through a whole
``ScriptContext`` (``Constr 0 [txInfo, redeemer, scriptInfo]``). Three groups:

* ``golden/...``: each Conway PV3 ``TxInfo`` from cardano-ledger's
  ``translations.cbor`` as a V3 ``ScriptContext``, each with one
  ``ScriptInfo`` built from its own contents (round robin over the six
  constructors and both spending shapes); the smallest one with all of them.
  Each is also asked as a ``V2.ScriptContext`` (which must fail).
* ``named/...``: hand-made mutations of a small V3 context, one per
  ``FromData`` branch the port claims (the bare V3 ``TxId``, ``Lovelace``
  fee, ``Rational`` normalisation and its zero-denominator guard,
  ``ChangedParameters`` accepting any ``Data``, the ``Constitution``
  wrapper, ``Maybe`` leniency, every sum type's out-of-range index, the
  ``ScriptContext`` arity) and the shapes of the older versions.
* ``mutation/...``: every node of the small context replaced, one at a time,
  by each of six other values, and every constructor node with a field
  dropped, a field added and its index moved.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from translation_instance import read_golden  # noqa: E402

from uplc.ast import (  # noqa: E402
    PlutusByteString,
    PlutusConstr,
    PlutusData,
    PlutusInteger,
    PlutusList,
    PlutusMap,
)
from uplc.data_codec import decode_data, encode_data  # noqa: E402
from uplc.ledger_api import v1, v2, v3  # noqa: E402
from uplc.ledger_api.ratio import Rational  # noqa: E402

V1_CONTEXT_DATA = (
    HERE.parent / "plutus_sources/1.71.0.0/plutus-ledger-api/test/Spec/v1-context-data"
)

B28 = bytes(range(28))
B32 = bytes(range(32))
PKC = v1.PubKeyCredential(v1.PubKeyHash(B28))
SC = v1.ScriptCredential(v1.ScriptHash(bytes(28 * [7])))


def small_tx_info() -> v3.TxInfo:
    """A V3 ``TxInfo`` that uses every field, with at most two entries each."""
    ref = v3.TxOutRef(v3.TxId(B32), 1)
    out = v2.TxOut(
        v1.Address(SC, v1.StakingHash(PKC)),
        v1.Value(
            v1.Map(
                [
                    (v1.CurrencySymbol(b""), v1.Map([(v1.TokenName(b""), 2_000_000)])),
                    (v1.CurrencySymbol(B28), v1.Map([(v1.TokenName(b"t"), 5)])),
                ]
            )
        ),
        v2.OutputDatumInline(v1.Datum(PlutusInteger(42))),
        v1.ScriptHash(bytes(28 * [7])),
    )
    gaid = v3.GovernanceActionId(v3.TxId(bytes(32 * [9])), 0)
    proposal = v3.ProposalProcedure(
        v1.Lovelace(100_000_000_000),
        PKC,
        v3.UpdateCommittee(
            gaid,
            [v3.ColdCommitteeCredential(SC)],
            v1.Map([(v3.ColdCommitteeCredential(PKC), 400)]),
            Rational(2, 3),
        ),
    )
    return v3.TxInfo(
        [v3.TxInInfo(ref, out)],
        [v3.TxInInfo(v3.TxOutRef(v3.TxId(B32), 0), out)],
        [out],
        v1.Lovelace(170_000),
        v3.MintValue(
            v1.Map([(v1.CurrencySymbol(B28), v1.Map([(v1.TokenName(b"t"), -3)]))])
        ),
        [
            v3.TxCertRegDeleg(
                SC,
                v3.DelegStakeVote(
                    v1.PubKeyHash(B28), v3.DRepWithCredential(v3.DRepCredential(PKC))
                ),
                v1.Lovelace(2_000_000),
            )
        ],
        v1.Map([(SC, v1.Lovelace(10))]),
        v1.Interval(
            v1.LowerBound(v1.Finite(v1.POSIXTime(1_000)), True),
            v1.UpperBound(v1.PosInf(), False),
        ),
        [v1.PubKeyHash(B28)],
        v1.Map([(v3.Spending(ref), v1.Redeemer(PlutusConstr(0, [])))]),
        v1.Map([(v1.DatumHash(B32), v1.Datum(PlutusByteString(b"d")))]),
        v3.TxId(bytes(32 * [1])),
        v1.Map(
            [
                (
                    v3.DRepVoter(v3.DRepCredential(SC)),
                    v1.Map([(gaid, v3.VoteYes())]),
                )
            ]
        ),
        [proposal],
        v1.Lovelace(5_000_000),
        None,
    )


def small_context() -> PlutusConstr:
    info = small_tx_info()
    ctx = v3.ScriptContext(
        info,
        v1.Redeemer(PlutusInteger(1)),
        v3.SpendingScript(info.tx_info_inputs[0].tx_in_info_out_ref, None),
    )
    d = ctx.to_data()
    assert isinstance(d, PlutusConstr)
    return d


# --- Data surgery -----------------------------------------------------------------

Path_ = Tuple[int, ...]


def _children(x: PlutusData) -> List[PlutusData]:
    if isinstance(x, PlutusConstr):
        return list(x.fields)
    if isinstance(x, PlutusList):
        return list(x.value)
    if isinstance(x, PlutusMap):
        return [c for kv in x.value for c in kv]
    return []


def _rebuild(x: PlutusData, children: List[PlutusData]) -> PlutusData:
    if isinstance(x, PlutusConstr):
        return PlutusConstr(x.constructor, children)
    if isinstance(x, PlutusList):
        return PlutusList(children)
    assert isinstance(x, PlutusMap)
    return PlutusMap(tuple(zip(children[0::2], children[1::2])))


def get(x: PlutusData, path: Path_) -> PlutusData:
    for i in path:
        x = _children(x)[i]
    return x


def put(x: PlutusData, path: Path_, new: PlutusData) -> PlutusData:
    if not path:
        return new
    cs = _children(x)
    cs[path[0]] = put(cs[path[0]], path[1:], new)
    return _rebuild(x, cs)


def paths(x: PlutusData) -> Iterator[Path_]:
    """Every node, depth first, in a fixed order."""
    stack: List[Tuple[Path_, PlutusData]] = [((), x)]
    while stack:
        p, node = stack.pop()
        yield p
        cs = _children(node)
        stack.extend(((*p, i), c) for i, c in reversed(list(enumerate(cs))))


ALTERNATIVES = (
    ("int", PlutusInteger(0)),
    ("bytes", PlutusByteString(b"")),
    ("list", PlutusList([])),
    ("map", PlutusMap(())),
    ("constr0", PlutusConstr(0, [])),
    ("constr7", PlutusConstr(7, [PlutusInteger(1)])),
)


def mutations(d: PlutusData) -> Dict[str, PlutusData]:
    out: Dict[str, PlutusData] = {}
    for p in paths(d):
        node = get(d, p)
        key = ".".join(map(str, p)) or "root"
        for name, alt in ALTERNATIVES:
            if alt != node:
                out[f"{key}={name}"] = put(d, p, alt)
        if isinstance(node, PlutusConstr):
            fs = list(node.fields)
            if fs:
                out[f"{key}:drop-last"] = put(
                    d, p, PlutusConstr(node.constructor, fs[:-1])
                )
            out[f"{key}:extra"] = put(
                d, p, PlutusConstr(node.constructor, [*fs, PlutusInteger(3)])
            )
            out[f"{key}:index+1"] = put(d, p, PlutusConstr(node.constructor + 1, fs))
    return out


# --- the small context's field paths -----------------------------------------------
#
# ScriptContext = Constr 0 [txInfo (0), redeemer (1), scriptInfo (2)];
# TxInfo fields in V3/Contexts.hs order (0..15).

TX_INFO = (0,)
F_INPUTS, F_REFS, F_OUTPUTS, F_FEE, F_MINT, F_CERTS, F_WDRL, F_RANGE = range(8)
F_SIGS, F_REDEEMERS, F_DATA, F_ID, F_VOTES, F_PROPOSALS, F_TREASURY, F_DONATION = range(
    8, 16
)


def _f(i: int) -> Path_:
    return (*TX_INFO, i)


# The UpdateCommittee proposal's quorum: proposals[0] -> action (field 2) -> quorum (field 3).
QUORUM = (*_f(F_PROPOSALS), 0, 2, 3)
CONSTITUTION_ACTION = (*_f(F_PROPOSALS), 0, 2)


def _constr(i: int, *fs: PlutusData) -> PlutusConstr:
    return PlutusConstr(i, list(fs))


def _i(n: int) -> PlutusInteger:
    return PlutusInteger(n)


def named_values() -> Dict[str, PlutusData]:
    ctx = small_context()
    info = get(ctx, TX_INFO)
    assert isinstance(info, PlutusConstr) and len(info.fields) == 16
    tid = get(ctx, _f(F_ID))
    gaid = v3.GovernanceActionId(v3.TxId(bytes(32 * [9])), 0).to_data()
    pkc = PKC.to_data()
    values: Dict[str, PlutusData] = {
        "small": ctx,
        # --- ScriptContext / TxInfo arity (IsData/TH.hs mkConstrPartsMatchPattern)
        "ctx-two-fields": _constr(0, *ctx.fields[:2]),
        "ctx-v2-shape": _constr(0, info, get(ctx, (2,))),
        "ctx-extra-field": _constr(0, *ctx.fields, _i(9)),
        "ctx-index-1": _constr(1, *ctx.fields),
        "info-15-fields": put(ctx, TX_INFO, _constr(0, *info.fields[:15])),
        "info-17-fields": put(ctx, TX_INFO, _constr(0, *info.fields, _i(9))),
        "info-12-fields-v2": put(ctx, TX_INFO, _constr(0, *info.fields[:12])),
        # --- V3.TxId is a bare B (V3/Tx.hs:43); V1's Constr 0 [B] does not parse
        "txid-wrapped": put(ctx, _f(F_ID), _constr(0, tid)),
        "txid-int": put(ctx, _f(F_ID), _i(1)),
        "txid-short": put(ctx, _f(F_ID), PlutusByteString(b"\x01")),
        "outref-txid-wrapped": put(
            ctx,
            (*_f(F_INPUTS), 0, 0, 0),
            _constr(0, get(ctx, (*_f(F_INPUTS), 0, 0, 0))),
        ),
        "gaid-txid-wrapped": put(
            ctx,
            (*_f(F_VOTES), 1, 0, 0),
            _constr(0, get(ctx, (*_f(F_VOTES), 1, 0, 0))),
        ),
        # --- fee is Lovelace (I), not a Value
        "fee-as-value": put(ctx, _f(F_FEE), get(ctx, (*_f(F_OUTPUTS), 0, 1))),
        "fee-negative": put(ctx, _f(F_FEE), _i(-1)),
        # --- MintValue: FromData does not enforce the no-zero-Ada invariant
        "mint-zero-ada": put(
            ctx,
            _f(F_MINT),
            PlutusMap(
                (
                    (
                        PlutusByteString(b""),
                        PlutusMap(((PlutusByteString(b""), _i(0)),)),
                    ),
                    *get(ctx, _f(F_MINT)).value,
                )
            ),
        ),
        "mint-empty-inner": put(
            ctx, _f(F_MINT), PlutusMap(((PlutusByteString(B28), PlutusMap(())),))
        ),
        "mint-as-list": put(ctx, _f(F_MINT), PlutusList([])),
        # --- withdrawals keyed by Credential, not StakingCredential (the V2 shape)
        "wdrl-staking-credential-key": put(
            ctx,
            _f(F_WDRL),
            PlutusMap(((_constr(0, SC.to_data()), _i(10)),)),
        ),
        "wdrl-duplicate-keys": put(
            ctx,
            _f(F_WDRL),
            PlutusMap(((SC.to_data(), _i(10)), (SC.to_data(), _i(11)))),
        ),
        # --- Maybe Lovelace (IsData/Instances.hs:24)
        "treasury-nothing-with-field": put(ctx, _f(F_TREASURY), _constr(1, _i(5))),
        "treasury-just-no-field": put(ctx, _f(F_TREASURY), _constr(0)),
        "treasury-index-2": put(ctx, _f(F_TREASURY), _constr(2)),
        "donation-just": put(ctx, _f(F_DONATION), _constr(0, _i(7))),
        "donation-bare-int": put(ctx, _f(F_DONATION), _i(7)),
        # --- Rational (Ratio.hs:156-174): normalised by unsafeRatio, d == 0 rejected
        "quorum-unreduced": put(ctx, QUORUM, _constr(0, _i(4), _i(6))),
        "quorum-negative-denominator": put(ctx, QUORUM, _constr(0, _i(1), _i(-2))),
        "quorum-both-negative": put(ctx, QUORUM, _constr(0, _i(-6), _i(-4))),
        "quorum-zero-numerator": put(ctx, QUORUM, _constr(0, _i(0), _i(5))),
        "quorum-zero-denominator": put(ctx, QUORUM, _constr(0, _i(3), _i(0))),
        "quorum-extra-field": put(ctx, QUORUM, _constr(0, _i(2), _i(3), _i(9))),
        "quorum-one-field": put(ctx, QUORUM, _constr(0, _i(2))),
        "quorum-index-1": put(ctx, QUORUM, _constr(1, _i(2), _i(3))),
        "quorum-as-list": put(ctx, QUORUM, PlutusList([_i(2), _i(3)])),
        "quorum-big": put(ctx, QUORUM, _constr(0, _i(-(2**70) * 3), _i(2**70 * 9))),
        # --- the governance actions
        "action-parameter-change-any-data": put(
            ctx,
            CONSTITUTION_ACTION,
            _constr(
                0, _constr(1), PlutusList([_i(1), PlutusByteString(b"x")]), _constr(1)
            ),
        ),
        "action-parameter-change-int": put(
            ctx,
            CONSTITUTION_ACTION,
            _constr(0, _constr(0, gaid), _i(5), _constr(0, PlutusByteString(B28))),
        ),
        "action-hard-fork": put(
            ctx, CONSTITUTION_ACTION, _constr(1, _constr(1), _constr(0, _i(11), _i(0)))
        ),
        "action-treasury-withdrawals": put(
            ctx,
            CONSTITUTION_ACTION,
            _constr(2, PlutusMap(((pkc, _i(1)),)), _constr(1)),
        ),
        "action-no-confidence": put(
            ctx, CONSTITUTION_ACTION, _constr(3, _constr(0, gaid))
        ),
        "action-new-constitution": put(
            ctx,
            CONSTITUTION_ACTION,
            _constr(5, _constr(1), _constr(0, _constr(0, PlutusByteString(B28)))),
        ),
        "action-new-constitution-unwrapped": put(
            ctx,
            CONSTITUTION_ACTION,
            _constr(5, _constr(1), _constr(0, PlutusByteString(B28))),
        ),
        "action-new-constitution-no-script": put(
            ctx, CONSTITUTION_ACTION, _constr(5, _constr(1), _constr(0, _constr(1)))
        ),
        "action-info": put(ctx, CONSTITUTION_ACTION, _constr(6)),
        "action-info-with-fields": put(ctx, CONSTITUTION_ACTION, _constr(6, _i(1))),
        "action-index-7": put(ctx, CONSTITUTION_ACTION, _constr(7)),
        # --- votes
        "vote-no": put(ctx, (*_f(F_VOTES), 1, 1), _constr(0)),
        "vote-abstain": put(ctx, (*_f(F_VOTES), 1, 1), _constr(2)),
        "vote-index-3": put(ctx, (*_f(F_VOTES), 1, 1), _constr(3)),
        "voter-committee": put(ctx, (*_f(F_VOTES), 0), _constr(0, pkc)),
        "voter-pool": put(ctx, (*_f(F_VOTES), 0), _constr(2, PlutusByteString(B28))),
        "voter-index-3": put(ctx, (*_f(F_VOTES), 0), _constr(3, pkc)),
        "voter-credential-wrapped": put(
            ctx, (*_f(F_VOTES), 0), _constr(1, _constr(0, pkc))
        ),
        "votes-inner-as-list": put(ctx, (*_f(F_VOTES), 1), PlutusList([])),
        # --- certificates: every TxCert constructor, then out of range
        "certs-index-11": put(ctx, (*_f(F_CERTS), 0), _constr(11, pkc)),
        "certs-dcert-shape": put(ctx, (*_f(F_CERTS), 0), _constr(0, _constr(0, pkc))),
        "drep-index-3": put(ctx, (*_f(F_CERTS), 0, 1, 1), _constr(3)),
        "delegatee-index-3": put(
            ctx, (*_f(F_CERTS), 0, 1), _constr(3, PlutusByteString(B28))
        ),
        # --- redeemer: any Data
        "redeemer-bytes": put(ctx, (1,), PlutusByteString(b"r")),
        "redeemer-map": put(ctx, (1,), PlutusMap(((_i(1), _i(2)),))),
        # --- ScriptInfo / ScriptPurpose out of range, and V1/V2 purposes
        "info-index-6": put(ctx, (2,), _constr(6, PlutusByteString(B28))),
        "purpose-index-6": put(
            ctx, (*_f(F_REDEEMERS), 0), _constr(6, PlutusByteString(B28))
        ),
        "spending-script-no-datum-field": put(ctx, (2,), _constr(1, get(ctx, (2, 0)))),
        "spending-script-v1-outref": put(
            ctx,
            (2,),
            _constr(
                1, _constr(0, _constr(0, PlutusByteString(B32)), _i(1)), _constr(1)
            ),
        ),
        "rewarding-staking-credential": put(
            ctx, (*_f(F_REDEEMERS), 0), _constr(2, _constr(0, pkc))
        ),
    }
    for name, cert in tx_cert_values().items():
        values[f"cert-{name}"] = put(ctx, (*_f(F_CERTS), 0), cert)
    for name, si in script_info_values(small_tx_info()).items():
        values[f"script-info-{name}"] = put(ctx, (2,), si)
        if name in _PURPOSE_OF:
            values[f"purpose-{name}"] = put(ctx, (*_f(F_REDEEMERS), 0), _purpose_of(si))
    # Older versions' contexts are not V3 contexts.
    values["v1-context-data"] = decode_data(V1_CONTEXT_DATA.read_bytes())
    babbage = read_golden("babbage")
    v2_info = next(i for i in babbage if i.version == "PV2").tx_info
    values["v2-golden-context"] = v2.ScriptContext(
        v2_info, v1.Spending(v1.TxOutRef(v1.TxId(B32), 0))
    ).to_data()
    return values


def tx_cert_values() -> Dict[str, PlutusData]:
    """One ``Data`` per ``TxCert`` constructor (V3/Contexts.hs:651-664)."""
    pkh = v1.PubKeyHash(B28)
    drep = v3.DRepCredential(SC)
    cold = v3.ColdCommitteeCredential(PKC)
    hot = v3.HotCommitteeCredential(SC)
    certs = {
        "reg-staking-nothing": v3.TxCertRegStaking(PKC, None),
        "reg-staking-just": v3.TxCertRegStaking(PKC, v1.Lovelace(2)),
        "unreg-staking": v3.TxCertUnRegStaking(SC, v1.Lovelace(2)),
        "deleg-staking-abstain": v3.TxCertDelegStaking(
            PKC, v3.DelegVote(v3.DRepAlwaysAbstain())
        ),
        "deleg-staking-no-confidence": v3.TxCertDelegStaking(
            PKC, v3.DelegVote(v3.DRepAlwaysNoConfidence())
        ),
        "deleg-staking-pool": v3.TxCertDelegStaking(SC, v3.DelegStake(pkh)),
        "reg-deleg": v3.TxCertRegDeleg(PKC, v3.DelegStake(pkh), v1.Lovelace(0)),
        "reg-drep": v3.TxCertRegDRep(drep, v1.Lovelace(500)),
        "update-drep": v3.TxCertUpdateDRep(drep),
        "unreg-drep": v3.TxCertUnRegDRep(drep, v1.Lovelace(500)),
        "pool-register": v3.TxCertPoolRegister(pkh, v1.PubKeyHash(B32)),
        "pool-retire": v3.TxCertPoolRetire(pkh, 300),
        "auth-hot": v3.TxCertAuthHotCommittee(cold, hot),
        "resign-cold": v3.TxCertResignColdCommittee(cold),
    }
    return {k: c.to_data() for k, c in certs.items()}


_PURPOSE_OF = {
    "minting": 0,
    "spending-nothing": 1,
    "rewarding": 2,
    "certifying": 3,
    "voting": 4,
    "proposing": 5,
}


def _purpose_of(si: PlutusData) -> PlutusData:
    """The ``ScriptPurpose`` of a ``ScriptInfo``: same index, the datum dropped."""
    assert isinstance(si, PlutusConstr)
    fs = list(si.fields)
    if si.constructor == 1:
        fs = fs[:1]
    return PlutusConstr(si.constructor, fs)


def script_info_values(info: v3.TxInfo) -> Dict[str, PlutusData]:
    """Each ``ScriptInfo`` constructor (V3/Contexts.hs:727-736), from ``info``'s own contents where it has them."""
    cs = next((c for c, _ in info.tx_info_mint.un_mint_value), v1.CurrencySymbol(B28))
    ref = (
        info.tx_info_inputs[0].tx_in_info_out_ref
        if info.tx_info_inputs
        else v3.TxOutRef(v3.TxId(B32), 0)
    )
    cred = next((c for c, _ in info.tx_info_wdrl), PKC)
    cert = (
        info.tx_info_tx_certs[0]
        if info.tx_info_tx_certs
        else v3.TxCertUpdateDRep(v3.DRepCredential(PKC))
    )
    voter = next(
        (v for v, _ in info.tx_info_votes), v3.StakePoolVoter(v1.PubKeyHash(B28))
    )
    proposal = (
        info.tx_info_proposal_procedures[0]
        if info.tx_info_proposal_procedures
        else v3.ProposalProcedure(v1.Lovelace(1), PKC, v3.InfoAction())
    )
    infos = {
        "minting": v3.MintingScript(cs),
        "spending-nothing": v3.SpendingScript(ref, None),
        "spending-just": v3.SpendingScript(ref, v1.Datum(PlutusList([_i(1)]))),
        "rewarding": v3.RewardingScript(cred),
        "certifying": v3.CertifyingScript(0, cert),
        "voting": v3.VotingScript(voter),
        "proposing": v3.ProposingScript(0, proposal),
    }
    return {k: s.to_data() for k, s in infos.items()}


def golden_values() -> Dict[str, PlutusData]:
    """Every Conway PV3 golden ``TxInfo`` in a V3 ``ScriptContext``."""
    pv3 = [i for i in read_golden("conway") if i.version == "PV3"]
    smallest = min(pv3, key=lambda i: len(encode_data(i.tx_info.to_data())))
    out: Dict[str, PlutusData] = {}
    for n, inst in enumerate(pv3):
        infos = script_info_values(inst.tx_info)
        kinds = sorted(infos) if inst is smallest else [sorted(infos)[n % len(infos)]]
        for kind in kinds:
            ctx = v3.ScriptContext(
                inst.tx_info,
                v1.Redeemer(PlutusConstr(0, [])),
                v3.ScriptInfo.from_data(infos[kind]),
            )
            out[f"conway/{inst.index}/{kind}"] = ctx.to_data()
    return out


def from_data_cases() -> Dict[str, dict]:
    cases: Dict[str, dict] = {}
    for name, d in golden_values().items():
        for ty in ("V3.ScriptContext", "V2.ScriptContext"):
            cases[f"golden/{name}@{ty}"] = {"type": ty, "data": encode_data(d).hex()}
    for name, d in named_values().items():
        cases[f"named/{name}@V3.ScriptContext"] = {
            "type": "V3.ScriptContext",
            "data": encode_data(d).hex(),
        }
    for name, d in mutations(small_context()).items():
        cases[f"mutation/{name}@V3.ScriptContext"] = {
            "type": "V3.ScriptContext",
            "data": encode_data(d).hex(),
        }
    return cases
