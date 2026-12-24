"""``ToData``/``FromData`` of uplc.ledger_api V1/V2 against the plutus 1.71.0.0 sources.

Evidence:

* **golden (sources)**: every ``makeIsDataIndexed`` / ``makeIsDataSchemaIndexed``
  splice in the copied ``PlutusLedgerApi.V1``/``V2`` modules
  (``tests/plutus_sources/1.71.0.0/plutus-ledger-api/src/``) is re-read, and
  each (type, constructor, index) must equal a Python class's
  ``HASKELL_TYPE``/``HASKELL_CONSTRUCTOR``/``CONSTR_INDEX``, both ways; the
  ``Bool`` and ``Maybe`` indices come from ``PlutusTx/IsData/Instances.hs``;
* **unit (plutus-tx semantics)**: the leniency of the TH-derived
  ``fromBuiltinData`` (``mkConstrPartsMatchPattern``: trailing fields are
  ignored, a field-less constructor accepts any fields) and its rejections;
  ``from_data`` never raises on any ``Data``;
* **oracle (pending)**: ``fromBuiltinData``/``toBuiltinData`` answers for the
  same cases from the ledger oracle (``tests/oracle/record_ledger_api_v1v2.py``),
  skipped until ``tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`` exists.
"""

from __future__ import annotations

import importlib
import inspect
import json
import re
import sys
from pathlib import Path

import pytest

from uplc.ast import (
    PlutusByteString,
    PlutusConstr,
    PlutusData,
    PlutusInteger,
    PlutusList,
    PlutusMap,
)
from uplc.data_codec import decode_data, encode_data
from uplc.ledger_api import is_data, v1, v2
from uplc.ledger_api.is_data import IsData

HERE = Path(__file__).resolve().parent
PLUTUS = HERE / "plutus_sources/1.71.0.0"
API = PLUTUS / "plutus-ledger-api/src/PlutusLedgerApi"
sys.path.insert(0, str(HERE / "oracle"))
sys.path.insert(0, str(HERE))
from ledger_api_v1v2_cases import (  # noqa: E402
    from_data_cases,
    from_data_values,
    purpose_values,
)

#: Python module -> the Haskell module whose splices it ports.
MODULES = {
    "uplc.ledger_api.v1.address": "V1/Address.hs",
    "uplc.ledger_api.v1.credential": "V1/Credential.hs",
    "uplc.ledger_api.v1.dcert": "V1/DCert.hs",
    "uplc.ledger_api.v1.interval": "V1/Interval.hs",
    "uplc.ledger_api.v1.tx": "V1/Tx.hs",
    "uplc.ledger_api.v1.contexts": "V1/Contexts.hs",
    "uplc.ledger_api.v2.tx": "V2/Tx.hs",
    "uplc.ledger_api.v2.contexts": "V2/Contexts.hs",
}
#: Splices of those modules with no Python counterpart (no TxInfo holds them).
NOT_PORTED = {("V1/Tx.hs", "ScriptTag"), ("V1/Tx.hs", "RedeemerPtr")}

_SPLICE = re.compile(r"makeIsData(?:Schema)?Indexed\s+''(\w+)\s*\[(.*?)\]", re.S)
_PAIR = re.compile(r"\('(\w+),\s*(\d+)\)")


def _splices(path: Path) -> dict:
    out = {}
    for m in _SPLICE.finditer(path.read_text()):
        out[m.group(1)] = {c: int(i) for c, i in _PAIR.findall(m.group(2))}
    return out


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
    hs = MODULES[module]
    theirs = {
        t: cs for t, cs in _splices(API / hs).items() if (hs, t) not in NOT_PORTED
    }
    assert theirs, hs
    assert _ours(module) == theirs


def test_not_ported_splices_exist():
    for hs, t in NOT_PORTED:
        assert t in _splices(API / hs)


def test_bool_and_maybe_indices():
    src = (PLUTUS / "plutus-tx/src/PlutusTx/IsData/Instances.hs").read_text()
    s = _splices_from_text(src)
    assert s["Bool"] == {"False": 0, "True": 1}
    assert s["Maybe"] == {"Just": 0, "Nothing": 1}
    assert "unstableMakeIsDataSchema ''(,)" in src  # pairs: constructor 0
    assert is_data.bool_to_data(False) == PlutusConstr(0, [])
    assert is_data.bool_to_data(True) == PlutusConstr(1, [])
    assert is_data.maybe_to_data(None, PlutusInteger) == PlutusConstr(1, [])
    assert is_data.maybe_to_data(3, PlutusInteger) == PlutusConstr(
        0, [PlutusInteger(3)]
    )
    assert is_data.pair_to_data((1, 2), PlutusInteger, PlutusInteger) == PlutusConstr(
        0, [PlutusInteger(1), PlutusInteger(2)]
    )


def _splices_from_text(text: str) -> dict:
    return {
        m.group(1): {c: int(i) for c, i in _PAIR.findall(m.group(2))}
        for m in _SPLICE.finditer(text)
    }


def test_newtypes_derive_to_data_through_the_newtype():
    """The bytestring/integer/data newtypes are their payload, not a ``Constr``."""
    for hs, names in {
        "V1/Crypto.hs": ["PubKeyHash"],
        "V1/Scripts.hs": [
            "Datum",
            "Redeemer",
            "ScriptHash",
            "DatumHash",
            "RedeemerHash",
        ],
        "V1/Time.hs": ["POSIXTime"],
        "V1/Value.hs": ["CurrencySymbol", "TokenName", "Value"],
    }.items():
        src = (API / hs).read_text()
        for n in names:
            m = re.search(
                rf"newtype {n} = .*?(?=\n(?:newtype|data|instance|\{{-|--)|\Z)",
                src,
                re.S,
            )
            assert m and "ToData" in m.group(0), (hs, n)
    b = b"\x01" * 28
    assert v1.PubKeyHash(b).to_data() == PlutusByteString(b)
    assert v1.ScriptHash(b).to_data() == PlutusByteString(b)
    assert v1.DatumHash(b).to_data() == PlutusByteString(b)
    assert v1.CurrencySymbol(b).to_data() == PlutusByteString(b)
    assert v1.TokenName(b"").to_data() == PlutusByteString(b"")
    assert v1.POSIXTime(5).to_data() == PlutusInteger(5)
    assert v1.Datum(PlutusInteger(1)).to_data() == PlutusInteger(1)
    assert v1.Value(v1.Map()).to_data() == PlutusMap(())
    # TxId is the exception: makeIsDataSchemaIndexed ''TxId [('TxId, 0)].
    assert v1.TxId(b).to_data() == PlutusConstr(0, [PlutusByteString(b)])


# --- FromData leniency and rejections (plutus-tx IsData/TH.hs) ------------------

PKH = PlutusByteString(b"\x02" * 28)


def test_trailing_fields_are_ignored():
    d = PlutusConstr(0, [PKH, PlutusInteger(9)])
    assert v1.Credential.from_data(d) == v1.PubKeyCredential(v1.PubKeyHash(PKH.value))


def test_fieldless_constructor_accepts_any_fields():
    assert v1.DCert.from_data(PlutusConstr(5, [PlutusInteger(1)])) == v1.DCertGenesis()
    assert is_data.parse(is_data.bool_from_data, PlutusConstr(1, [PKH])) is True
    nothing = PlutusConstr(1, [PKH, PKH])
    assert (
        is_data.parse(
            lambda d: is_data.maybe_from_data(d, is_data.integer_from_data), nothing
        )
        is None
    )


def test_too_few_fields_wrong_index_wrong_kind():
    assert v1.Credential.from_data(PlutusConstr(0, [])) is None
    assert v1.Credential.from_data(PlutusConstr(2, [PKH])) is None
    assert v1.Credential.from_data(PKH) is None
    assert v1.Value.from_data(PlutusList([])) is None
    assert v1.PubKeyHash.from_data(PlutusInteger(0)) is None
    assert v1.POSIXTime.from_data(PKH) is None
    assert is_data.parse(is_data.bool_from_data, PlutusConstr(2, [])) is None


def test_value_keeps_order_and_duplicates():
    cs = PlutusByteString(b"\x03" * 28)
    inner = PlutusMap(((PlutusByteString(b"a"), PlutusInteger(0)),))
    d = PlutusMap(((cs, inner), (PlutusByteString(b""), PlutusMap(())), (cs, inner)))
    v = v1.Value.from_data(d)
    assert v is not None and len(v.get_value) == 3
    assert v.to_data() == d


#: ``purpose_values()`` name -> the value ``from_data`` must build.
_H28 = bytes(range(28))
PURPOSES = {
    "minting": v1.Minting(v1.CurrencySymbol(_H28)),
    "rewarding-hash": v1.Rewarding(
        v1.StakingHash(v1.ScriptCredential(v1.ScriptHash(_H28)))
    ),
    "rewarding-ptr": v1.Rewarding(v1.StakingPtr(1, 2, 3)),
    "certifying-retire": v1.Certifying(v1.DCertPoolRetire(v1.PubKeyHash(_H28), 5)),
    "certifying-delegate-ptr": v1.Certifying(
        v1.DCertDelegDelegate(v1.StakingPtr(7, 0, 1), v1.PubKeyHash(_H28))
    ),
}


def test_purposes_the_goldens_never_reach():
    """``Minting``, ``Rewarding``, ``Certifying`` and ``StakingPtr``, in V1 and V2 contexts."""
    values = from_data_values()
    assert set(purpose_values()) == set(PURPOSES)
    for name, expected in PURPOSES.items():
        for T, key in ((v1.ScriptContext, "v1ctx"), (v2.ScriptContext, "v2ctx")):
            d = values[f"{key}/purpose-{name}"]
            ctx = T.from_data(d)
            assert ctx is not None, (key, name)
            assert ctx.script_context_purpose == expected
            assert ctx.to_data() == d
            assert encode_data(ctx.to_data()) == encode_data(d)
        assert v1.ScriptPurpose.from_data(purpose_values()[name]) == expected
        assert expected.to_data() == purpose_values()[name]


def _mutations(d: PlutusData):
    """Every node of ``d`` replaced, one at a time, by each of a few other values."""
    alternatives = [
        PlutusInteger(0),
        PlutusByteString(b""),
        PlutusList([]),
        PlutusMap(()),
        PlutusConstr(0, []),
        PlutusConstr(7, [PlutusInteger(1)]),
    ]
    paths = []
    stack = [((), d)]
    while stack:
        path, x = stack.pop()
        paths.append(path)
        if isinstance(x, PlutusConstr):
            stack.extend(((*path, i), f) for i, f in enumerate(x.fields))
        elif isinstance(x, PlutusList):
            stack.extend(((*path, i), f) for i, f in enumerate(x.value))

    def replace(x, path, new):
        if not path:
            return new
        i, rest = path[0], path[1:]
        if isinstance(x, PlutusConstr):
            fs = list(x.fields)
            fs[i] = replace(fs[i], rest, new)
            return PlutusConstr(x.constructor, fs)
        vs = list(x.value)
        vs[i] = replace(vs[i], rest, new)
        return PlutusList(vs)

    for path in paths:
        for alt in alternatives:
            yield replace(d, path, alt)


@pytest.mark.parametrize(
    "T",
    [v1.ScriptContext, v2.ScriptContext, v1.TxInfo, v2.TxInfo],
    ids=lambda t: t.__module__ + "." + t.__name__,
)
def test_from_data_never_raises(T):
    base = decode_data(
        (PLUTUS / "plutus-ledger-api/test/Spec/v1-context-data").read_bytes()
    )
    n = 0
    for d in _mutations(base):
        r = T.from_data(d)
        if r is not None:
            # Whatever parses re-encodes to a value that parses to itself.
            assert T.from_data(r.to_data()) == r
        n += 1
    assert n > 100


# --- the oracle answers (pending) ------------------------------------------------

GOLDEN_PATH = HERE / "golden" / "ledger_api_v1v2_1.71.0.0.golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text()) if GOLDEN_PATH.exists() else None
needs_golden = pytest.mark.skipif(
    GOLDEN is None,
    reason="ledger_api_v1v2_1.71.0.0.golden.json is not recorded yet (needs the "
    "plutus.ledger_api_from_data ledger-oracle operation, see "
    "tests/oracle/record_ledger_api_v1v2.py)",
)

_TYPES = {
    "V1.ScriptContext": v1.ScriptContext,
    "V2.ScriptContext": v2.ScriptContext,
    "V1.TxInfo": v1.TxInfo,
    "V2.TxInfo": v2.TxInfo,
}
FROM_DATA = {k: c for k, c in from_data_cases().items() if c["type"] in _TYPES}


def test_from_data_cases_are_built():
    assert len(from_data_values()) >= 15
    assert len(FROM_DATA) == 4 * len(from_data_values())


@needs_golden
@pytest.mark.parametrize("name", sorted(FROM_DATA))
def test_from_data_matches_haskell(name):
    case = FROM_DATA[name]
    answer = GOLDEN["from_data"][name]["answer"]
    assert answer["ok"] is True
    parsed = _TYPES[case["type"]].from_data(decode_data(bytes.fromhex(case["data"])))
    assert (parsed is not None) == answer["parsed"]
    if parsed is not None:
        assert encode_data(parsed.to_data()).hex() == answer["data"]
