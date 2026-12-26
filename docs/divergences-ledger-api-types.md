# Where `uplc.ledger_api.v1`/`v2`/`v3` differ from plutus-ledger-api 1.71.0.0

This page covers the V1, V2 and V3 script-context types (`uplc/ledger_api/v1/`,
`uplc/ledger_api/v2/`, `uplc/ledger_api/v3/`, `uplc/ledger_api/is_data.py`,
`uplc/ledger_api/assoc_map.py`, `uplc/ledger_api/ratio.py`). They port the
types of `PlutusLedgerApi.V1`, `PlutusLedgerApi.V2` and `PlutusLedgerApi.V3`
(with `PlutusTx.Ratio.Rational`) and their `ToData`/`FromData` instances. A node
builds a `TxInfo`, turns it into `Data` with `to_data()`, and passes that
`Data` to the script. What must agree with Haskell is therefore the `Data`,
byte for byte. Each entry gives the Haskell reference, the uplc entry point,
and whether the difference is **reachable from the ledger path**, meaning it
could change the `Data` a script sees or the verdict of a `from_data`.

When the general divergences page (`docs/divergences.md`) lands, these
entries move into it.

## Summary

| # | Divergence | Entry point | Reachable from the ledger path |
|---|---|---|---|
| 1 | Equality of `Map` and `MintValue` (and of the `TxInfo`s holding them) is structural | `Map.__eq__`, the dataclasses' `__eq__` | no |
| 2 | `UnsafeFromData` is not ported | none | no |
| 3 | Field types are not checked when a value is built | the dataclass constructors | only through a caller bug |
| 4 | Not ported: `ScriptTag`, `RedeemerPtr`, the on-chain helpers, the interval and value algebra, the `Rational` arithmetic | none | no |
| 5 | Names: `OutputDatumInline`, `DRepWithCredential`, positional fields | `uplc.ledger_api.v2.OutputDatumInline`, `uplc.ledger_api.v3.DRepWithCredential` | no |
| 6 | Limits of the evidence | the tests | see the entry |
| 7 | The oracle has no `V3.TxInfo` `FromData` type; V3 `FromData` is checked through `V3.ScriptContext` | the tests | no |

## 1. `Map` and `MintValue` equality is structural

**Haskell:** `instance (Haskell.Ord k, Haskell.Eq v) => Haskell.Eq (Map k v)`
compares `Data.Map.fromList` of both sides (plutus-tx 1.71.0.0,
`PlutusTx/AssocMap.hs:91`). Entry order does not matter, and for a duplicate
key only the last value counts. `PlutusTx.Eq` has no `Map` instance at all
(Note [No PlutusTx.Eq for types with AssocMap], `V2/Contexts.hs`).

**uplc:** `uplc.ledger_api.assoc_map.Map` is a frozen dataclass over a tuple of
pairs. Two maps are equal only with the same entries in the same order. The
V2 and V3 `TxInfo`s, whose withdrawals, redeemers, datums and (V3) votes are
maps, inherit this. The same holds for `V3.MintValue`: Haskell's `Eq
MintValue` compares `mintValueMinted` and `mintValueBurned` of both sides
(`V3/MintValue.hs:72-74`), so it ignores order, zero quantities and empty
token maps; uplc's compares the stored entries. `toData` of a `MintValue` is
its map as stored (`deriving newtype ToData`, `V3/MintValue.hs:67`), so again
the structural equality is the one that matches the bytes.

**Reachable: no.** Equality is not part of `toData`. `toBuiltinData (Map es)`
keeps the order and the duplicates (`AssocMap.hs:101`), and so does
`Map.to_data`. Structural equality is the stricter test, so a caller who
compares a built `TxInfo` with a golden can only get a false mismatch, never a
false match.

## 2. `UnsafeFromData` is not ported

**Haskell:** every type also derives `UnsafeFromData`
(`PlutusTx/IsData/TH.hs`, `unsafeFromDataClause`), which on-chain code uses.

**uplc:** only `fromBuiltinData` (`from_data`) is ported.

**Reachable: no.** A node never decodes a script context. Scripts do, inside
the evaluator, with their own compiled code.

## 3. Field types are not checked when a value is built

**Haskell:** the type system rules out, for example, an `Address` whose
credential is an `Integer`.

**uplc:** the dataclasses accept any Python value. `to_data()` on a wrongly
built value raises an `AttributeError` or a `TypeError`, or builds `Data`
that Haskell could never produce. `from_data` builds only well-typed values.

**Reachable: only through a bug in the caller** (the ledger translation). The
vibe-node translation is tested against the `translations.cbor` goldens.

## 4. What is not ported

`ScriptTag` and `RedeemerPtr` (`V1/Tx.hs:79-90`; no `TxInfo` holds them), the
on-chain helper functions of the `Contexts.hs` modules (`findOwnInput`,
`valueSpent`, ...), the algebra of `Interval.hs` and `Value.hs`, and the
arithmetic, ordering and JSON instances of `PlutusTx.Ratio` (only
`Rational`, `unsafeRatio`, `ratio`, `euclid` and the `Data` instances are
ported; `unsafe_ratio` raises `ZeroDivisionError` where Haskell's
`unsafeRatio` calls `traceError`). Of `V3/MintValue.hs`, `emptyMintValue`,
`mintValueToMap`, `mintValueMinted` and `mintValueBurned` are ported.
`V3.Committee` is ported although no `V3.TxInfo` field holds one.
`tests/test_ledger_api_v1v2_is_data.py` lists the two unported splices
explicitly, so a new splice in a vendor bump fails the test.

**Reachable: no.**

## 5. Names

The Haskell constructor `OutputDatum Datum` shares its name with its type. In
uplc the type is `OutputDatum` and the constructor is `OutputDatumInline`
(`HASKELL_CONSTRUCTOR = "OutputDatum"`, index 2). Positional Haskell fields
get Python names: `LowerBound`/`UpperBound` have `extended` and `closure`,
`StakingPtr` has `slot`, `tx_ix` and `cert_ix`, and `DatumHash` and
`RedeemerHash`, which have no accessor in Haskell, have `get_datum_hash` and
`get_redeemer_hash`.

In V3 the Haskell constructor `DRep DRepCredential` shares its name with its
type: the type is `DRep` and the constructor is `DRepWithCredential`
(`HASKELL_CONSTRUCTOR = "DRep"`, index 0). Positional V3 fields get Python
names from the Haskell comments where there are some (`TxCertPoolRegister`:
`pool_id`, `pool_vrf`; `Certifying`/`Proposing`: `index`; `UpdateCommittee`:
`removed`, `added`, `quorum`), and the credential newtypes have
`credential`. Record fields keep the Haskell names in snake case, checked
against the sources in field order (`test_record_fields_are_haskells_in_order`).

**Reachable: no** (names only).

## 6. Limits of the evidence

* **Shapes:** every V1 and V2 `TxInfo` in cardano-ledger's Babbage and Conway
  goldens (87 + 87) decodes strictly. Constructor indices are re-read from the
  plutus sources. `toData` of plutus's `v1-context-data` re-encodes to the
  file's bytes.
* **Haskell's answers are recorded.** vibe-node's ledger oracle
  (`plutus.tx_info_to_data`, `plutus.ledger_api_from_data`; cardano-node
  11.2.4's libraries, image ID in the golden) gives the `toData` bytes of the
  174 golden V1/V2 `TxInfo`s and the `fromBuiltinData` verdicts and re-encodings
  of 104 V1/V2 cases; ours are equal on all of them
  (`tests/oracle/record_ledger_api_v1v2.py`,
  `tests/golden/ledger_api_v1v2_1.71.0.0.golden.json`). The golden keeps each
  request's SHA-256, checked against the current cases.
* The goldens contain no `Minting`, `Rewarding` or `Certifying` purpose and no
  `StakingPtr`. Those constructors are covered by the unit tests and by the
  oracle cases only.
* **V3 shapes:** all 26 `TxInfoPV3` results of the Conway golden decode
  strictly into `uplc.ledger_api.v3`. Their `toData` bytes equal the
  oracle's `plutus.tx_info_to_data` answers (recorded in the V1/V2 golden)
  on all 26. Splice indices are re-read from `V3/Contexts.hs` and `V3/Tx.hs`,
  record field names and order from the same sources.
* **V3 `fromBuiltinData`:** 1253 oracle verdicts (`plutus.ledger_api_from_data`
  at type `V3.ScriptContext`, and `V2.ScriptContext` on the golden contexts),
  and for every `Just` the SHA-256 of the re-encoding, equal ours on all of
  them (`tests/oracle/ledger_api_v3_cases.py`,
  `tests/golden/ledger_api_v3_1.71.0.0.golden.json`): the 26 golden `TxInfo`s
  in contexts with every `ScriptInfo` constructor, 94 named branches
  (`Rational` normalisation and its zero-denominator guard, the bare V3
  `TxId`, the `Lovelace` fee, `ChangedParameters` accepting any `Data`, every
  `TxCert`, out-of-range indices, the older versions' contexts) and 1095
  mutations of a small context.
* The Conway goldens' V3 redeemers are all `Spending`, and no `TxInfo` holds
  a `ScriptInfo`, a `ScriptContext` or a `Committee`: those, and
  `TxCertUpdateDRep`, are covered by the oracle cases only (`Committee` only
  through `UpdateCommittee`'s `Rational`, not as a whole).
* The V3 half of `ContextDecoding.hs` (V1 data does not parse as a V3
  context) passes.

## 7. No `V3.TxInfo` type in the oracle's `from_data` operation

**Haskell:** `fromBuiltinData @V3.TxInfo` is the TH-derived instance of the
splice at `V3/Contexts.hs:745`.

**uplc:** `uplc.ledger_api.v3.TxInfo.from_data` ports it. The ledger oracle's
`plutus.ledger_api_from_data` op accepts `V1.ScriptContext`,
`V2.ScriptContext`, `V3.ScriptContext`, `V1.TxInfo` and `V2.TxInfo`, but not
`V3.TxInfo`, so the V3 `TxInfo` decoder is checked against Haskell only as
the first field of a `V3.ScriptContext`. Every named case and mutation of the
`TxInfo` is sent that way, and the context's other two fields are valid, so
the verdict is the `TxInfo`'s.

**Reachable: no.** This is a gap in the evidence, not in the code: a node
never parses a `TxInfo`, and a `TxInfo` verdict differs from its context's
only if the context's own fields fail, which the cases rule out.
