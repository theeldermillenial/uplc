"""``ToData``/``FromData`` of uplc.ledger_api V3 against the plutus 1.71.0.0 sources and the ledger oracle.

Evidence:

* **golden (sources)**: every ``makeIsDataSchemaIndexed`` splice in the copied
  ``PlutusLedgerApi.V3.Contexts`` and ``V3.Tx``
  (``tests/plutus_sources/1.71.0.0/plutus-ledger-api/src/``) is re-read, and
  each (type, constructor, index) must equal a Python class's
  ``HASKELL_TYPE``/``HASKELL_CONSTRUCTOR``/``CONSTR_INDEX``, both ways; the
  newtypes whose ``Data`` is their payload are checked against their
  ``deriving newtype`` clauses;
* **oracle (Haskell answers)**: ``fromBuiltinData @V3.ScriptContext`` verdicts
  and ``toBuiltinData`` re-encodings for 1253 cases
  (``tests/oracle/ledger_api_v3_cases.py``: the 26 Conway PV3 golden
  ``TxInfo``\\ s in contexts with every ``ScriptInfo``, the named branches,
  and the mutations of a small context), from the ledger oracle, recorded in
  ``tests/golden/ledger_api_v3_1.71.0.0.golden.json``;
* **unit (plutus-tx semantics)**: ``Rational``'s ``unsafeRatio``
  normalisation, ``MintValue``'s minted/burned split.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import inspect
import json
import re
import sys
from pathlib import Path

import pytest

from uplc.ast import PlutusByteString, PlutusConstr, PlutusInteger, PlutusMap
from uplc.data_codec import decode_data, encode_data
from uplc.ledger_api import v1, v2, v3
from uplc.ledger_api.is_data import IsData
from uplc.ledger_api.ratio import Rational, euclid, ratio, unsafe_ratio

HERE = Path(__file__).resolve().parent
PLUTUS = HERE / "plutus_sources/1.71.0.0"
API = PLUTUS / "plutus-ledger-api/src/PlutusLedgerApi"
sys.path.insert(0, str(HERE / "oracle"))
sys.path.insert(0, str(HERE))
from ledger_api_v3_cases import from_data_cases, mutations, small_context  # noqa: E402

MODULES = {
    "uplc.ledger_api.v3.contexts": "V3/Contexts.hs",
    "uplc.ledger_api.v3.tx": "V3/Tx.hs",
}

_SPLICE = re.compile(r"makeIsData(?:Schema)?Indexed\s+''(\w+)\s*\[(.*?)\]", re.S)
_PAIR = re.compile(r"\('(\w+),\s*(\d+)\)")


def _splices(path: Path) -> dict:
    return {
        m.group(1): {c: int(i) for c, i in _PAIR.findall(m.group(2))}
        for m in _SPLICE.finditer(path.read_text())
    }


def _ours(module: str) -> dict:
    mod = importlib.import_module(module)
    out: dict = {}
    for _, cls in inspect.getmembers(mod, inspect.isclass):
        if (
            cls.__module__ == module
            and issubclass(cls, IsData)
            and cls.HASKELL_CONSTRUCTOR
        ):
            out.setdefault(cls.HASKELL_TYPE, {})[
                cls.HASKELL_CONSTRUCTOR
            ] = cls.CONSTR_INDEX
    return out


@pytest.mark.parametrize("module", sorted(MODULES))
def test_constructor_indices_match_the_splices(module):
    theirs = _splices(API / MODULES[module])
    assert theirs
    assert _ours(module) == theirs


def test_the_contexts_splices_are_all_there():
    assert sorted(_splices(API / "V3/Contexts.hs")) == sorted(
        [
            "DRep",
            "Delegatee",
            "TxCert",
            "Voter",
            "Vote",
            "GovernanceActionId",
            "Committee",
            "Constitution",
            "ProtocolVersion",
            "GovernanceAction",
            "ProposalProcedure",
            "ScriptPurpose",
            "ScriptInfo",
            "TxInInfo",
            "TxInfo",
            "ScriptContext",
        ]
    )


def _newtype_derives_to_data(src: str, name: str) -> bool:
    m = re.search(
        rf"newtype {name} = .*?(?=\n(?:newtype|data|instance|\{{-|--|\$\(|[a-z]\w* ::)|\Z)",
        src,
        re.S,
    )
    return bool(m) and re.search(r"deriving newtype[^)]*\bToData\b", m.group(0), re.S)


def test_newtypes_derive_to_data_through_the_newtype():
    """Their ``Data`` is the payload's, not a ``Constr`` (``deriving newtype``)."""
    for hs, names in {
        "V3/Contexts.hs": [
            "ColdCommitteeCredential",
            "HotCommitteeCredential",
            "DRepCredential",
            "ChangedParameters",
        ],
        "V3/Tx.hs": ["TxId"],
        "V3/MintValue.hs": ["MintValue"],
        "V1/Value.hs": ["Lovelace"],
    }.items():
        src = (API / hs).read_text()
        for n in names:
            assert _newtype_derives_to_data(src, n), (hs, n)
    # Constitution is a newtype with a splice: Constr 0 [maybe].
    assert "Constitution" in _splices(API / "V3/Contexts.hs")
    assert "TxId" not in _splices(API / "V3/Tx.hs")
    b = b"\x01" * 32
    assert v3.TxId(b).to_data() == PlutusByteString(b)
    assert v1.TxId(b).to_data() == PlutusConstr(0, [PlutusByteString(b)])
    assert v1.Lovelace(5).to_data() == PlutusInteger(5)
    cred = v1.PubKeyCredential(v1.PubKeyHash(b[:28]))
    for t in (v3.ColdCommitteeCredential, v3.HotCommitteeCredential, v3.DRepCredential):
        assert t(cred).to_data() == cred.to_data()
    assert v3.ChangedParameters(PlutusInteger(1)).to_data() == PlutusInteger(1)
    assert v3.MintValue(v1.Map()).to_data() == PlutusMap(())
    assert v3.Constitution(None).to_data() == PlutusConstr(0, [PlutusConstr(1, [])])


def _record_fields(src: str, name: str) -> list:
    """The field names of ``data/newtype <name> = <Con> { f1 :: ..., f2 :: ... }``, in order."""
    src = re.sub(r"\{-.*?-\}", "", src, flags=re.S)
    src = re.sub(r"--[^\n]*", "", src)
    m = re.search(rf"(?:data|newtype) {name} = \w+\s*\{{(.*?)\}}", src, re.S)
    assert m, name
    return re.findall(r"(?:^|,)\s*(\w+)\s*::", m.group(1))


def _snake(name: str) -> str:
    return re.sub(r"([A-Z])", r"_\1", name).lower()


@pytest.mark.parametrize(
    ("hs", "cls"),
    [
        ("V3/Contexts.hs", v3.TxInfo),
        ("V3/Contexts.hs", v3.ScriptContext),
        ("V3/Contexts.hs", v3.TxInInfo),
        ("V3/Contexts.hs", v3.GovernanceActionId),
        ("V3/Contexts.hs", v3.Committee),
        ("V3/Contexts.hs", v3.Constitution),
        ("V3/Contexts.hs", v3.ProtocolVersion),
        ("V3/Contexts.hs", v3.ProposalProcedure),
        ("V3/Tx.hs", v3.TxOutRef),
        ("V3/Tx.hs", v3.TxId),
        ("V3/MintValue.hs", v3.MintValue),
        ("V1/Value.hs", v1.Lovelace),
    ],
    ids=lambda x: getattr(x, "__name__", x),
)
def test_record_fields_are_haskells_in_order(hs, cls):
    """Same-typed fields (the two treasury ``Maybe Lovelace``\\ s) are told apart only by name."""
    theirs = [_snake(f) for f in _record_fields((API / hs).read_text(), cls.__name__)]
    assert [f.name for f in dataclasses.fields(cls)] == theirs


# --- Rational (PlutusTx/Ratio.hs) --------------------------------------------------


def test_ratio_source_is_the_one_ported():
    src = (PLUTUS / "plutus-tx/src/PlutusTx/Ratio.hs").read_text()
    assert "toBuiltinData (Rational n d) = P.toBuiltinData (n, d)" in src
    assert "guard (d P./= P.zero)" in src
    assert "P.pure P.. unsafeRatio n P.$ d" in src
    assert "d P.< P.zero = unsafeRatio (P.negate n) (P.negate d)" in src


@pytest.mark.parametrize(
    ("n", "d", "expected"),
    [
        (4, 6, (2, 3)),
        (1, -2, (-1, 2)),
        (-6, -4, (3, 2)),
        (0, 5, (0, 1)),
        (0, -5, (0, 1)),
        (-7, 7, (-1, 1)),
        (5, 1, (5, 1)),
        (-(2**70) * 3, 2**70 * 9, (-1, 3)),
    ],
)
def test_unsafe_ratio_normalises(n, d, expected):
    r = unsafe_ratio(n, d)
    assert (r.numerator, r.denominator) == expected
    parsed = Rational.from_data(PlutusConstr(0, [PlutusInteger(n), PlutusInteger(d)]))
    assert parsed == r
    assert parsed.to_data() == PlutusConstr(
        0, [PlutusInteger(expected[0]), PlutusInteger(expected[1])]
    )


def test_rational_rejections_and_leniency():
    z = PlutusConstr(0, [PlutusInteger(1), PlutusInteger(0)])
    assert Rational.from_data(z) is None
    assert ratio(1, 0) is None
    with pytest.raises(ZeroDivisionError):
        unsafe_ratio(1, 0)
    assert Rational.from_data(PlutusConstr(0, [PlutusInteger(1)])) is None
    assert (
        Rational.from_data(PlutusConstr(1, [PlutusInteger(1), PlutusInteger(2)]))
        is None
    )
    extra = PlutusConstr(0, [PlutusInteger(2), PlutusInteger(4), PlutusInteger(9)])
    assert Rational.from_data(extra) == Rational(1, 2)
    assert euclid(-2, 4) == 2 and euclid(0, 5) == 5


# --- MintValue (V3/MintValue.hs) ----------------------------------------------------


def test_mint_value_minted_and_burned():
    cs, cs2 = v1.CurrencySymbol(b"\x01" * 28), v1.CurrencySymbol(b"\x02" * 28)
    a, b = v1.TokenName(b"a"), v1.TokenName(b"b")
    m = v3.MintValue(
        v1.Map([(cs, v1.Map([(a, 5), (b, -3)])), (cs2, v1.Map([(a, -1)]))])
    )
    assert v3.mint_value_minted(m) == v1.Value(v1.Map([(cs, v1.Map([(a, 5)]))]))
    assert v3.mint_value_burned(m) == v1.Value(
        v1.Map([(cs, v1.Map([(b, 3)])), (cs2, v1.Map([(a, 1)]))])
    )
    assert v3.mint_value_to_map(m) is m.un_mint_value
    assert v3.empty_mint_value().to_data() == PlutusMap(())


# --- the oracle answers ------------------------------------------------------------

GOLDEN = json.loads(
    (HERE / "golden" / "ledger_api_v3_1.71.0.0.golden.json").read_text()
)
CASES = from_data_cases()
_TYPES = {"V3.ScriptContext": v3.ScriptContext, "V2.ScriptContext": v2.ScriptContext}


def test_from_data_cases_are_built():
    groups = {k.split("/")[0] for k in CASES}
    assert groups == {"golden", "named", "mutation"}
    assert len(CASES) >= 1000
    assert len([k for k in CASES if k.startswith("mutation/")]) >= 500


@pytest.mark.parametrize("group", ["golden", "named", "mutation"])
def test_from_data_matches_haskell(group):
    mismatches = []
    n = 0
    for name, case in CASES.items():
        if not name.startswith(group + "/"):
            continue
        n += 1
        answer = GOLDEN["from_data"][name]["answer"]
        assert answer["ok"] is True
        parsed = _TYPES[case["type"]].from_data(
            decode_data(bytes.fromhex(case["data"]))
        )
        if (parsed is not None) != answer["parsed"]:
            mismatches.append((name, "verdict", answer["parsed"]))
        elif parsed is not None:
            raw = encode_data(parsed.to_data())
            if hashlib.sha256(raw).hexdigest() != answer["data_sha256"]:
                mismatches.append((name, "re-encoding"))
    assert n > 0
    assert mismatches == []


def test_the_oracle_cases_reach_both_verdicts():
    verdicts = {}
    for name, e in GOLDEN["from_data"].items():
        verdicts.setdefault(name.split("/")[0], set()).add(e["answer"]["parsed"])
    assert verdicts == {
        "golden": {True, False},
        "named": {True, False},
        "mutation": {True, False},
    }


@pytest.mark.parametrize(
    ("name", "parsed"),
    [
        ("txid-wrapped", False),
        ("fee-as-value", False),
        ("mint-zero-ada", True),
        ("quorum-zero-denominator", False),
        ("quorum-unreduced", True),
        ("action-parameter-change-any-data", True),
        ("action-new-constitution-unwrapped", False),
        ("treasury-nothing-with-field", True),
        ("ctx-two-fields", False),
        ("ctx-extra-field", True),
        ("v1-context-data", False),
        ("v2-golden-context", False),
    ],
)
def test_key_branches(name, parsed):
    """The branches the port claims, by name, with Haskell's verdict."""
    key = f"named/{name}@V3.ScriptContext"
    assert GOLDEN["from_data"][key]["answer"]["parsed"] is parsed
    d = decode_data(bytes.fromhex(CASES[key]["data"]))
    assert (v3.ScriptContext.from_data(d) is not None) is parsed


def test_unreduced_quorum_is_normalised_on_reencoding():
    key = "named/quorum-unreduced@V3.ScriptContext"
    d = decode_data(bytes.fromhex(CASES[key]["data"]))
    ctx = v3.ScriptContext.from_data(d)
    action = ctx.script_context_tx_info.tx_info_proposal_procedures[
        0
    ].pp_governance_action
    assert action.quorum == Rational(2, 3)
    assert ctx.to_data() != d


def test_from_data_never_raises_and_reparses():
    n = 0
    for d in mutations(small_context()).values():
        r = v3.ScriptContext.from_data(d)
        if r is not None:
            assert v3.ScriptContext.from_data(r.to_data()) == r
        n += 1
    assert n > 500
