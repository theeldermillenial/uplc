# Where `uplc.ledger_api.v1`/`v2` differ from plutus-ledger-api 1.71.0.0

This page covers the V1 and V2 script-context types (`uplc/ledger_api/v1/`,
`uplc/ledger_api/v2/`, `uplc/ledger_api/is_data.py`,
`uplc/ledger_api/assoc_map.py`). They port the types of `PlutusLedgerApi.V1`
and `PlutusLedgerApi.V2` and their `ToData`/`FromData` instances. A node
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
| 1 | Equality of `Map` (and of the V2 `TxInfo` holding it) is structural | `Map.__eq__`, the dataclasses' `__eq__` | no |
| 2 | `UnsafeFromData` is not ported | none | no |
| 3 | Field types are not checked when a value is built | the dataclass constructors | only through a caller bug |
| 4 | Not ported: `ScriptTag`, `RedeemerPtr`, the on-chain helpers, the interval and value algebra | none | no |
| 5 | Names: `OutputDatumInline`, positional fields | `uplc.ledger_api.v2.OutputDatumInline` | no |
| 6 | Limits of the evidence | the tests | see the entry |

## 1. `Map` equality is structural

**Haskell:** `instance (Haskell.Ord k, Haskell.Eq v) => Haskell.Eq (Map k v)`
compares `Data.Map.fromList` of both sides (plutus-tx 1.71.0.0,
`PlutusTx/AssocMap.hs:91`). Entry order does not matter, and for a duplicate
key only the last value counts. `PlutusTx.Eq` has no `Map` instance at all
(Note [No PlutusTx.Eq for types with AssocMap], `V2/Contexts.hs`).

**uplc:** `uplc.ledger_api.assoc_map.Map` is a frozen dataclass over a tuple of
pairs. Two maps are equal only with the same entries in the same order. The
V2 `TxInfo`, whose withdrawals, redeemers and datums are maps, inherits this.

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
on-chain helper functions of `Contexts.hs` (`findOwnInput`, `valueSpent`, ...),
and the algebra of `Interval.hs` and `Value.hs`.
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
* The V3 half of `ContextDecoding.hs` (V1 data does not parse as a V3
  context) waits for `uplc.ledger_api.v3` (M7.5.9b).
