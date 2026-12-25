"""The requests ``record_ledger_api_v1v2.py`` sends to the ledger oracle.

Two groups:

* ``TX_INFO``: every ``tiResult`` of cardano-ledger's Babbage and Conway
  ``translations.cbor`` goldens (``tests/translation_instance.py``), sent as
  its ``Serialise VersionedTxInfo`` bytes; the oracle answers ``serialiseData
  (toBuiltinData txInfo)``. PV3 results are sent too: their answers are the
  V3 ``ToData`` evidence (``tests/test_ledger_api_v3_translations.py``).
* ``FROM_DATA``: ``Data`` values (the plutus ``v1-context-data`` and
  deterministic mutations of it) and the ledger-API type to parse them as;
  the oracle answers whether ``fromBuiltinData`` gives ``Just`` and, if so,
  ``serialiseData (toBuiltinData parsed)``. The mutations exercise the
  ``FromData`` leniency ``uplc.ledger_api.is_data`` claims (extra trailing
  constructor fields dropped, a field-less constructor accepting any fields)
  and the rejections (too few fields, a wrong index, a ``List`` where a
  ``Map`` is expected). It also sends V1 and V2 contexts with every
  ``ScriptPurpose`` constructor the goldens never reach (``Minting``,
  ``Rewarding``, ``Certifying``, and ``StakingPtr`` inside them).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from translation_instance import read_golden  # noqa: E402

from uplc.ast import (
    PlutusByteString,
    PlutusConstr,
    PlutusData,
    PlutusInteger,
    PlutusList,
    PlutusMap,
)  # noqa: E402
from uplc.data_codec import decode_data, encode_data  # noqa: E402

V1_CONTEXT_DATA = (
    HERE.parent / "plutus_sources/1.71.0.0/plutus-ledger-api/test/Spec/v1-context-data"
)

#: The types the ``plutus.ledger_api_from_data`` op knows. The V3 cases are in
#: ``ledger_api_v3_cases.py``; the V3 verdicts here are on V1/V2 data.
FROM_DATA_TYPES = (
    "V1.ScriptContext",
    "V2.ScriptContext",
    "V3.ScriptContext",
    "V1.TxInfo",
    "V2.TxInfo",
)


def tx_info_cases() -> Dict[str, dict]:
    cases: Dict[str, dict] = {}
    for era in ("babbage", "conway"):
        for inst in read_golden(era):
            cases[f"{era}/{inst.index}"] = {
                "version": inst.version,
                "tx_info": inst.result_bytes.hex(),
            }
    return cases


def _with_fields(c: PlutusConstr, fields) -> PlutusConstr:
    return PlutusConstr(c.constructor, list(fields))


def _set_tx_info(ctx: PlutusConstr, tx_info: PlutusData) -> PlutusConstr:
    return _with_fields(ctx, [tx_info, *ctx.fields[1:]])


def _set_field(c: PlutusConstr, i: int, value: PlutusData) -> PlutusConstr:
    fs = list(c.fields)
    fs[i] = value
    return _with_fields(c, fs)


def from_data_values() -> Dict[str, PlutusData]:
    """Named ``Data`` values built from ``v1-context-data``."""
    ctx = decode_data(V1_CONTEXT_DATA.read_bytes())
    assert isinstance(ctx, PlutusConstr)
    info = ctx.fields[0]
    assert isinstance(info, PlutusConstr)
    rng = info.fields[6]
    lower = rng.fields[0]
    extra = PlutusInteger(7)
    values: Dict[str, PlutusData] = {
        "v1ctx": ctx,
        "v1ctx/info": info,
        # ScriptContext with a third, unexpected field: TH matching drops it.
        "v1ctx/ctx-extra-field": _with_fields(ctx, [*ctx.fields, extra]),
        # TxInfo with an 11th field.
        "v1ctx/info-extra-field": _set_tx_info(
            ctx, _with_fields(info, [*info.fields, extra])
        ),
        # TxInfo missing its last field (txInfoId).
        "v1ctx/info-short": _set_tx_info(ctx, _with_fields(info, info.fields[:-1])),
        # ScriptContext constructor index 1.
        "v1ctx/ctx-index-1": PlutusConstr(1, list(ctx.fields)),
        # The lower bound's closure: True with a stray field (Bool has no fields).
        "v1ctx/closure-with-field": _set_tx_info(
            ctx,
            _set_field(
                info,
                6,
                _set_field(rng, 0, _set_field(lower, 1, PlutusConstr(1, [extra]))),
            ),
        ),
        # The closure as Constr 2: not a Bool.
        "v1ctx/closure-index-2": _set_tx_info(
            ctx,
            _set_field(
                info, 6, _set_field(rng, 0, _set_field(lower, 1, PlutusConstr(2, [])))
            ),
        ),
        # txInfoId as a bare bytestring (the V3 shape) instead of Constr 0 [B].
        "v1ctx/txid-bare": _set_tx_info(
            ctx, _set_field(info, 9, info.fields[9].fields[0])
        ),
        # txInfoWdrl as a Map (the V2 shape) instead of a List of pairs.
        "v1ctx/wdrl-as-map": _set_tx_info(ctx, _set_field(info, 5, PlutusMap(()))),
        # txInfoData entry as a List pair instead of Constr 0 [k, v].
        "v1ctx/data-entry-list": _set_tx_info(
            ctx,
            _set_field(
                info,
                8,
                PlutusList(
                    [PlutusList([PlutusByteString(b"\x00" * 32), PlutusInteger(0)])]
                ),
            ),
        ),
        "int": PlutusInteger(0),
        "empty-constr-0": PlutusConstr(0, []),
    }
    # The first V1 and the first V2 TxInfo of the Babbage golden, as Data: each
    # parsed as the other version's TxInfo (and as a ScriptContext) too.
    golden = read_golden("babbage")
    for version in ("PV1", "PV2"):
        inst = next(i for i in golden if i.version == version)
        values[f"babbage/{inst.index}/{version}-info"] = inst.tx_info.to_data()
    # The goldens' purposes are all Spending and hold no StakingPtr, so the
    # other ScriptPurpose constructors (V1/Contexts.hs:306-313) are sent here,
    # in a V1 context and in a V2 context built on the first V2 golden TxInfo.
    v2_info = next(i for i in golden if i.version == "PV2").tx_info.to_data()
    v2ctx = PlutusConstr(0, [v2_info, ctx.fields[1]])
    values["v2ctx"] = v2ctx
    for name, purpose in purpose_values().items():
        values[f"v1ctx/purpose-{name}"] = _with_fields(ctx, [info, purpose])
        values[f"v2ctx/purpose-{name}"] = _with_fields(v2ctx, [v2_info, purpose])
    return values


def purpose_values() -> Dict[str, PlutusData]:
    """``ScriptPurpose`` ``Data`` for the constructors the goldens never reach.

    Shapes from the splices: ``ScriptPurpose`` (V1/Contexts.hs:306-313),
    ``StakingCredential`` and ``Credential`` (V1/Credential.hs:75-76) and
    ``DCert`` (V1/DCert.hs:83-92).
    """
    h28 = PlutusByteString(bytes(range(28)))
    return {
        # Minting CurrencySymbol
        "minting": PlutusConstr(0, [h28]),
        # Rewarding (StakingHash (ScriptCredential h))
        "rewarding-hash": PlutusConstr(2, [PlutusConstr(0, [PlutusConstr(1, [h28])])]),
        # Rewarding (StakingPtr 1 2 3)
        "rewarding-ptr": PlutusConstr(
            2,
            [PlutusConstr(1, [PlutusInteger(1), PlutusInteger(2), PlutusInteger(3)])],
        ),
        # Certifying (DCertPoolRetire pkh 5)
        "certifying-retire": PlutusConstr(
            3, [PlutusConstr(4, [h28, PlutusInteger(5)])]
        ),
        # Certifying (DCertDelegDelegate (StakingPtr 7 0 1) pkh)
        "certifying-delegate-ptr": PlutusConstr(
            3,
            [
                PlutusConstr(
                    2,
                    [
                        PlutusConstr(
                            1, [PlutusInteger(7), PlutusInteger(0), PlutusInteger(1)]
                        ),
                        h28,
                    ],
                )
            ],
        ),
    }


def from_data_cases() -> Dict[str, dict]:
    cases: Dict[str, dict] = {}
    for name, d in from_data_values().items():
        for ty in FROM_DATA_TYPES:
            cases[f"{name}@{ty}"] = {"type": ty, "data": encode_data(d).hex()}
    return cases
