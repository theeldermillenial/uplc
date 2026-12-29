# Notices

uplc is released under the MIT licence (`LICENSE.txt`). Some files in this
repository come from other projects, under the terms listed here.

## Plutus conformance test cases (Apache-2.0)

* `tests/conformance/plutus-1.71.0.0/` is copied verbatim from
  `plutus-conformance/test-cases/uplc/evaluation` of
  [IntersectMBO/plutus](https://github.com/IntersectMBO/plutus) at tag
  `1.71.0.0` (commit `261766ad1d582bce8c86bad1af7a3b0e5355b21c`).
  Copyright 2023 Input Output Global, Inc. Licensed under the Apache License,
  Version 2.0; the licence and the upstream `NOTICE` are next to the files.

## Plutus sources and recorded answers (Apache-2.0)

* `tests/plutus_sources/1.71.0.0/` holds unmodified copies of the plutus
  sources the tests read their expectations from (`DataStability.hs`,
  `Builtins.hs`, `Universe.hs`, `Version.hs`, `CostModelInterface.hs`,
  `Common/Versions.hs`, `Common/ProtocolVersions.hs`, the `ParamName.hs`
  modules and `costModelParamNames.golden.txt`), taken from
  [IntersectMBO/plutus](https://github.com/IntersectMBO/plutus) at tag
  `1.71.0.0` (commit `261766ad1d582bce8c86bad1af7a3b0e5355b21c`), with the
  upstream `LICENSE.md` and `NOTICE.md`. Copyright 2024 Intersect MBO,
  licensed under the Apache License, Version 2.0.
* `tests/golden/data_oracle_1.71.0.0.json`,
  `tests/golden/flat_mutations.golden.json`,
  `tests/golden/batch6_builtins.golden.json`,
  `tests/golden/value_array_constants.golden.json`,
  `tests/golden/semantics_variants.golden.json`,
  `tests/golden/costing_1.71.0.0.golden.json`,
  `tests/golden/dump_cost_model_1.71.0.0.golden.json`,
  `tests/golden/corpus_variants.golden.json` and
  `tests/golden/crypto_boundaries.golden.json` record the outputs of the
  plutus 1.71.0.0 `uplc` executable on the inputs those tests build (for
  `dump_cost_model`, `uplc dump-cost-model` under semantics variants A to G;
  for `corpus_variants`, the conformance corpus above evaluated under
  semantics variants A to F). The keys, messages and signatures in
  `tests/oracle/crypto_boundary_cases.py` are taken from, or derived from, the
  conformance corpus's `test-vector-01` cases.
* `tests/golden/corpus_error_classes.golden.json`,
  `tests/golden/deep_terms.golden.json`,
  `tests/golden/max_budget.golden.json` and
  `tests/golden/random_terms.golden.json` record the plutus 1.71.0.0 `uplc
  evaluate` error, result and budget for the conformance corpus's failing
  cases, for the deep programs of `tests/oracle/deep_term_cases.py`, for
  the whole-transaction-budget programs of `tests/oracle/max_budget_cases.py`
  and for the seeded random terms of `tests/oracle/random_term_cases.py`.

* `tests/plutus_sources/1.71.0.0/plutus-ledger-api/test/Spec/v1-context-data`
  and `ContextDecoding.hs`, the `PlutusLedgerApi.V1` modules `Address.hs`,
  `Contexts.hs`, `Credential.hs`, `Crypto.hs`, `DCert.hs`, `Interval.hs`,
  `Scripts.hs`, `Time.hs`, `Tx.hs` and `Value.hs`, the `PlutusLedgerApi.V2`
  modules `Contexts.hs` and `Tx.hs`, the `PlutusLedgerApi.V3` modules
  `Contexts.hs`, `MintValue.hs` and `Tx.hs`, and the plutus-tx modules
  `plutus-tx/src/PlutusTx/IsData/Class.hs`, `IsData/Instances.hs`,
  `IsData/TH.hs`, `Blueprint/TH.hs` and `Ratio.hs` are unmodified copies from
  the same tag, under the same licence (the `LICENSE.md` and `NOTICE.md`
  above). The tests of `uplc/ledger_api/v1`, `v2` and `v3` read their
  expectations from them.
* The requests of `tests/oracle/ledger_api_v1v2_cases.py` and
  `tests/oracle/ledger_api_v3_cases.py` are built from `v1-context-data` and
  from the cardano-ledger goldens below.
* `tests/golden/ledger_api_v1v2_1.71.0.0.golden.json` and
  `tests/golden/ledger_api_v3_1.71.0.0.golden.json` record the answers of
  vibe-node's ledger oracle (cardano-node 11.2.4's plutus-ledger-api
  1.71.0.0 and cardano-ledger libraries) on those requests.

## cardano-ledger translation goldens (Apache-2.0)

* `tests/cardano_ledger_sources/8af7a3a/` holds unmodified copies of
  `eras/babbage/impl/golden/translations.cbor`,
  `eras/conway/impl/golden/translations.cbor` and
  `eras/alonzo/impl/testlib/Test/Cardano/Ledger/Alonzo/Translation/TranslationInstance.hs`
  from [IntersectMBO/cardano-ledger](https://github.com/IntersectMBO/cardano-ledger)
  at commit `8af7a3a915a28ddfb091948dadc90b5609376a07` (the version
  cardano-node 11.2.4 pins), with the upstream `LICENSE` and `NOTICE`.
  Copyright 2018-2023 Input Output Global Inc (IOG), licensed under the
  Apache License, Version 2.0. `tests/test_ledger_api_v1v2_translations.py`
  pins the SHA-256 of both goldens.

## Plutus cost models (Apache-2.0)

* `uplc/cost_model_files/plutus-1.71.0.0/builtinCostModel{A,B,C,D,E}.json`
  and `cekMachineCosts{A,B,C,D,E}.json` are copied verbatim from
  `plutus-core/cost-model/data/` of
  [IntersectMBO/plutus](https://github.com/IntersectMBO/plutus) at tag
  `1.71.0.0` (commit `261766ad1d582bce8c86bad1af7a3b0e5355b21c`), with the
  upstream `LICENSE.md` and `NOTICE.md` next to them. Copyright 2024 Intersect
  MBO, licensed under the Apache License, Version 2.0.
* The entries for the builtins with flat tags 87-105, and the
  `replicateByte` entry, in `uplc/cost_model_files/base/builtinCostModel.json`
  come from the same `builtinCostModelE.json`. `tests/test_costing_fidelity.py`
  pins the SHA-256 of every file in `plutus-1.71.0.0/` to the files at that tag.

## Code ported from SteelSwap/vibe-node (MIT)

The following were ported from [SteelSwap/vibe-node](https://github.com/SteelSwap/vibe-node)
(which is AGPL-3.0) and released under the MIT licence by the copyright holder
for inclusion in uplc:

| uplc file | vibe-node source |
|---|---|
| `uplc/data_codec.py` | #182, `packages/vibe-cardano/src/vibe/cardano/plutus/core/data.py@d537438` |
| `uplc/flat_decoder.py` (decoder), `uplc/flat_encoder.py` (`encode_program`) | #183, `packages/vibe-cardano/src/vibe/cardano/plutus/core/flat.py@0bd9fdc` |
| `uplc/universe.py` | #183, `packages/vibe-cardano/src/vibe/cardano/plutus/core/universe.py@0bd9fdc` |
| `uplc/value.py` | #183, `packages/vibe-cardano/src/vibe/cardano/plutus/core/value.py@0bd9fdc` |
| builtin tags 87-105 in `uplc/ast.py` | #183, `packages/vibe-cardano/src/vibe/cardano/plutus/core/default_fun.py@0bd9fdc` |
| `uplc/ledger_api/` | #181, `packages/vibe-cardano/src/vibe/cardano/plutus/ledger_api/*.py@8ba5575` |
| `tests/test_data_codec.py`, `tests/haskell_data.py`, `tests/data_oracle_cases.py` | #182, `packages/vibe-cardano/tests/plutus/core/test_data_*.py`, `src/vibe/cardano/testing/{haskell_data,plutus_data_oracle}.py@d537438` |
| `tests/test_flat_hooks.py`, `tests/test_flat_mutations.py` | #183, `packages/vibe-cardano/tests/plutus/core/test_flat_*.py@0bd9fdc` |
| `tests/test_ledger_api_versions.py`, `tests/test_ledger_api_param_name.py` | #181, `packages/vibe-cardano/tests/plutus/ledger_api/test_{versions,param_name}.py@8ba5575` |
| the workloads of `tests/oracle/max_budget_cases.py` | m7.5.0, `benchmarks/plutus_feasibility.py@a2216872` |
| the workloads of `tests/oracle/cek_timing_gate_cases.py` (`GATE_EXTRA`) | m7.5.6, `infra/devnet/scripts/cek_timing_gate.py@df2c8ec1` |
| `tests/golden/cek_timing_gate_m7.5.6.golden.json` (recorded by the plutus 1.71.0.0 `uplc`) | m7.5.6, `infra/devnet/results/m7.5.6/golden.json@b435b98b` |

`uplc/ledger_api/is_data.py`, `uplc/ledger_api/assoc_map.py`,
`uplc/ledger_api/ratio.py`, `uplc/ledger_api/v1/`, `uplc/ledger_api/v2/`,
`uplc/ledger_api/v3/` and their tests were written for uplc (MIT) and are not
ported from vibe-node.
