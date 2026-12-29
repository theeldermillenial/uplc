Untyped Plutus Language Core 
==================================================
[![CI/CD](https://github.com/OpShin/uplc/actions/workflows/build.yml/badge.svg)](https://github.com/OpShin/uplc/actions/workflows/build.yml)
 [![PyPI version](https://badge.fury.io/py/uplc.svg)](https://pypi.org/project/uplc/)
 ![PyPI - Python Version](https://img.shields.io/pypi/pyversions/uplc.svg)
 [![PyPI - Status](https://img.shields.io/pypi/status/uplc.svg)](https://pypi.org/project/uplc/)
[![Coverage Status](https://coveralls.io/repos/github/OpShin/uplc/badge.svg?branch=master)](https://coveralls.io/github/OpShin/uplc?branch=master)

This is a basic library to support creating and manipulating programs written in [UPLC](https://blog.hachi.one/post/an-introduction-to-plutus-core/).

## Installation

Install Python 3.10 or higher and make sure you have `pip` installed.
Then run

```bash
pip install uplc
```

### Crypto libraries (required)

The signature-verification and BLS12-381 builtins need native libraries, and
`import uplc` fails with `uplc.crypto_libs.CryptoLibraryError` when one is
missing or unusable. A missing library never shows up later as a failed
script. This mirrors plutus-core's default `with-crypto` build, which links
the libraries, as cardano-node does.

| Library | Used for | Version cardano-node 11.2.4 links | How uplc gets it |
|---|---|---|---|
| libsecp256k1 | ECDSA and Schnorr (secp256k1) | 0.3.2 (`bitcoin-core/secp256k1` tag `v0.3.2`, commit `acf5c55a`; iohk-nix `cea7b9b1`) | system library, through `python-secp256k1-cardano` |
| blst | BLS12-381 | 0.3.15 (`supranational/blst` tag `v0.3.15`, commit `6d960cd0`, portable build; iohk-nix `cea7b9b1`) | `pyblst`, pinned to the `theeldermillenial/pyblst` fork, which compiles in blst 0.3.15 from that commit (PyPI's pyblst bundles blst 0.3.16); `uplc.crypto_libs.BLST_VERSION` reports it |
| libsodium | Ed25519 | IOG fork `input-output-hk/libsodium@dbb48cce` | `pynacl` (bundles its own libsodium) |

`python-secp256k1-cardano`, `pyblst` and `pynacl` are dependencies of uplc.
libsecp256k1 is not: install it yourself. `install_secp256k1.sh` builds and
installs the pinned 0.3.2 with the configure flags iohk-nix uses
(`PREFIX` sets the prefix, default `/usr/local`):

```bash
bash install_secp256k1.sh
```

The library is loaded from the path in `PYSECP_SO`, or else from the default
library search path (`ctypes.util.find_library("secp256k1")`). Nothing
auto-detects other locations: if the library is elsewhere (for example
Homebrew's `/opt/homebrew/lib` on macOS), set `PYSECP_SO`:

```bash
export PYSECP_SO=/usr/local/lib/libsecp256k1.dylib   # or .so on Linux
```

The import checks that the library has the extrakeys and schnorrsig modules
and the 0.2.0+ API. It cannot read the library version, so matching 0.3.2 is
up to you; `uplc.crypto_libs.SECP256K1_PATH` tells you which file was loaded.

The pyblst fork (a uv source in `pyproject.toml`) has no prebuilt wheels:
`uv sync` builds it from source at the pinned commit, which needs a Rust
toolchain (`cargo`) and a C compiler.

**Opt-out for tooling only.** `UPLC_WITHOUT_CRYPTO=1` (set before the import)
mirrors a `-with-crypto` build of plutus-core: uplc imports without
libsecp256k1 or pyblst, the hashes still work, and the signature and BLS12-381
builtins raise `uplc.crypto_libs.CryptoDisabledError` when evaluated. That error
derives from `BaseException`, so it escapes the evaluation instead of becoming a
script failure. Use it only to parse, print or build scripts. **A node, or
anything that decides whether a script passes, must never set it**; check
`uplc.crypto_libs.CRYPTO_DISABLED` is `False`.

## Usage

This tool may be used to parse, reformat (/dump), evaluate or build contract artifacts from UPLC code.

```bash
# Check validity of a source file
uplc parse examples/fibonacci.uplc

# Dump a source file in the plutus-core 1.71 textual syntax (the only syntax uplc reads and prints)
uplc dump examples/fibonacci.uplc --unique-varnames

# Evaluate a UPLC program on UPLC input
uplc eval examples/fibonacci.uplc "(con integer 5)"

# Evaluate with a given builtin semantics variant (A-G) and its cost model, as `uplc evaluate -S`.
# The program is evaluated as written, without optimisation, so result and budget match Haskell's.
uplc eval --semantics-variant G examples/fibonacci.uplc "(con integer 5)"

# Build smart contract artifacts from the UPLC program
uplc build examples/fibonacci.uplc

# This package can also be used to analyze built contracts (output from any Smart Contract Language)
uplc dump build/fibonacci/script.cbor --from-cbor

# You can also apply additional parameters to a script using the build command
uplc build script.cbor --from-cbor "(con integer 5)"

# Show all options
uplc --help
```

### Evaluating as the ledger does

Plutus builtins behave and cost differently across protocol versions and ledger
languages: plutus calls these the builtin semantics variants A to G, each with
a cost model (A to E; F uses D's and G uses E's). `uplc.ledger_api.machine_parameters`
picks them as the ledger does:

```python
from uplc.ledger_api.machine_parameters import machine_parameters_for
from uplc.ledger_api.versions import PlutusLedgerLanguage
from uplc.tools import eval, parse

program = parse("(program 1.1.0 [[(builtin consByteString) (con integer 256)] (con bytestring #)])")
# PlutusV3 at protocol version 11 is variant E (consByteString fails on 256 there).
# Pass the on-chain cost model as ledger_params, a list of ints in ParamName order.
mp = machine_parameters_for(PlutusLedgerLanguage.PlutusV3, 11, ledger_params=None)
result = eval(
    program,
    semantics_variant=mp.semantics_variant,
    builtin_cost_model=mp.builtin_cost_model,
    cek_machine_cost_model=mp.cek_machine_cost_model,
    builtin_caser=mp.builtin_caser(program.version),
)
```

Without these arguments `eval` uses variant C with the bundled PlutusV3 network
configuration.

The ledger's own entry points (plutus-ledger-api 1.71.0.0) are ported too:
`uplc.ledger_api.serialised_script.deserialise_script` (`deserialiseScript`,
raising the four `ScriptDecodeError` constructors),
`uplc.ledger_api.evaluation_context.mk_evaluation_context` (`mkEvaluationContext`)
and `uplc.ledger_api.eval.evaluate_script_restricting` / `evaluate_script_counting`.
They return `(logs, budget-or-EvaluationError)`; `str()` of an `EvaluationError`
is Haskell's `show`, the text a node puts into a `PlutusFailure`.

These entry points are the only ones that promise the ledger's behaviour. The
`eval` example above, `unflatten` without a ledger language and the command
line are general tooling, and they are stricter or looser than Haskell in
places. [`docs/divergences.md`](docs/divergences.md) lists every known
difference from plutus 1.71.0.0, and for each one whether the ledger path can
reach it. A node must call only the ledger entry points.

Costing follows plutus-core 1.71.0.0: argument sizes are the `memoryUsage`
streams of `ExMemoryUsage` (pairs measure `maxBound`, values that are not
constants measure 1), costing functions use saturating `SatInt` arithmetic
throughout, a builtin's budget is spent element by element, and machine steps
are spent in batches of 200 (`defaultSlippage`). A budget whose components both
exceed `maxBound` counts (as `uplc evaluate -c`); any other budget restricts
(as `uplc evaluate -R`), and `Machine.remaining_budget` is what Haskell prints.

### Evaluation results and errors

`eval` returns a `ComputationResult` with `result`, `logs` and `cost`. The CEK
machine (`uplc.machine`, a port of plutus-core's
`UntypedPlutusCore.Evaluation.Machine.Cek.Internal`) runs on de Bruijn
indices with a skew-binary random-access list as its environment, and none of
its passes recurse, so programs of any depth evaluate as the Haskell machine
evaluates them.

A failed evaluation's `result` is a `uplc.evaluation_exception.CekEvaluationException`,
mirroring plutus-core's `CekEvaluationException`:

* `StructuralError` subclasses are the `MachineError`s (applying a non-function,
  forcing a non-delay, a missing `case` branch, a structural unlifting error, ...);
* `OperationalError` subclasses are the `CekUserError`s: `CekEvaluationFailure`
  (`error`, or a failing builtin), `CekOutOfExError` (out of budget, with the
  overspent `remaining` budget) and `CekCaseBuiltinError`.

A builtin fails a script (`CekEvaluationFailure`) by raising
`uplc.ast.BuiltinEvaluationFailure`, or one of the Python errors its libraries
signal failure with: `ArithmeticError` (the integer divisions,
`integerToByteString`), `ValueError` (BLS12-381 decoding and hashing,
`decodeUtf8`, the Value builtins) and `IndexError`. Every other Python
exception raised while evaluating (a `TypeError`, `AttributeError`,
`RecursionError`, ...) is a bug in uplc: it propagates out of `eval` instead
of becoming a script failure. A builtin's arguments are unlifted left to right
before it is costed, as in Haskell: the first argument of the wrong type is a
structural `UnliftingMachineError`, the first one out of the bounds of its
Haskell type (`Int`, `Word8`, `Word64`) an operational `CekEvaluationFailure`. A program with a
free variable anywhere in it fails with `FreeVariableError` before evaluation,
with zero cost. That is what the `uplc` executable's `deBruijnTerm` does for a
named program. The ledger's `checkScope` is narrower (it does not look into
`constr` fields or `case` branches); `uplc.ledger_api.eval` follows it. The result term is discharged when
`result` is first read; `value` holds the machine value.

### Script-context types (plutus-ledger-api V1, V2 and V3)

`uplc.ledger_api.v1`, `uplc.ledger_api.v2` and `uplc.ledger_api.v3` port the
types of `PlutusLedgerApi.V1`, `PlutusLedgerApi.V2` and `PlutusLedgerApi.V3`
(plutus-ledger-api 1.71.0.0): `TxInfo`, `ScriptContext`, `ScriptPurpose`,
`TxInInfo`, `TxOut`, `TxOutRef`, `TxId`, `Address`, `Credential`,
`StakingCredential`, `Value`, `Lovelace`, `CurrencySymbol`, `TokenName`,
`Interval`, `POSIXTime`, `DCert`, `OutputDatum`, the hash newtypes, `Datum`
and `Redeemer`, and for V3 also `ScriptInfo`, `MintValue`, `TxCert` and the
CIP-1694 types (`Voter`, `Vote`, `DRep`, `Delegatee`, `GovernanceActionId`,
`GovernanceAction`, `ProposalProcedure`, `Committee`, `Constitution`,
`ProtocolVersion`, `ChangedParameters`), with `PlutusTx.AssocMap.Map` as
`uplc.ledger_api.assoc_map.Map` and `PlutusTx.Ratio.Rational` as
`uplc.ledger_api.ratio.Rational`. Each has `to_data()` (`toBuiltinData`)
returning uplc's `PlutusData`, and `from_data(d)` (`fromBuiltinData`)
returning the value or `None` for `Nothing`. The constructor indices are the
ones in the Haskell `makeIsData*Indexed` splices, and `from_data` is as
lenient as the TH-derived Haskell instance (a constructor with extra
trailing fields still parses) and normalises a `Rational` as `unsafeRatio`
does. The ledger's translation into these types (cardano-ledger's
`Cardano.Ledger.*.TxInfo`) is not part of uplc.

```python
from uplc.data_codec import decode_data, encode_data
from uplc.ledger_api import v1, v2, v3

ctx = v1.ScriptContext.from_data(decode_data(raw))   # None if it is not a V1 context
assert v2.ScriptContext.from_data(ctx.to_data()) is None
assert v3.ScriptContext.from_data(ctx.to_data()) is None
script_arg = encode_data(ctx.to_data())
```

A V3 script takes one argument, `v3.ScriptContext(tx_info, redeemer,
script_info)`; its `TxInfo` has the fee as `Lovelace`, the `TxId` as a bare
bytestring, and the votes, proposals and treasury fields.

The evidence: plutus's own `ContextDecoding` test data, every V1/V2/V3
`TxInfo` in cardano-ledger's Babbage and Conway `translations.cbor` goldens,
and the splices re-read from the plutus sources
(`tests/test_ledger_api_v1v2_*.py`, `tests/test_ledger_api_v3_*.py`).
Haskell's own answers are recorded from vibe-node's ledger oracle
(cardano-node 11.2.4's plutus-ledger-api 1.71.0.0;
`tests/oracle/record_ledger_api_v1v2.py`, `record_ledger_api_v3.py`):
`toData` bytes for the 200 golden `TxInfo`s (174 V1/V2, 26 V3),
`fromBuiltinData` verdicts for 104 V1/V2 cases and 1253 V3 cases, all equal
to ours. Known differences are in `docs/divergences-ledger-api-types.md`.

## The random-term differential

`tests/test_random_term_differential.py` checks the CEK machine against the
plutus 1.71.0.0 `uplc` on a seeded corpus of random closed terms
(`tests/oracle/random_term_cases.py`): Hypothesis draws from this package's
own strategies in `tests/test_roundtrips.py`, plus applications of every
builtin to arguments of its type (and sometimes of the wrong type, with the
wrong number of forces, or partially), `case` over `constr` values and over
builtin constants, `delay`, `force` and `error` in every position, and the
size-dependent integer and bytestring builtins on arguments of very different
sizes. For
each term the golden file `tests/golden/random_terms.golden.json` holds what
Haskell's `uplc evaluate` gives under builtin semantics variant G and its cost
model E: in counting mode the result (as flat, so up to alpha-equivalence) or
the error class, and the exact budget; in restricting mode, at a seeded limit
below, at or above the cost, the outcome and the remaining budget. The terms
are stored in the golden file, so the test needs neither the Haskell
executable nor the same Hypothesis version. To record it again, with the
oracle sidecar image of vibe-node's `infra/plutus-oracle`:
```
PYTHONHASHSEED=0 python tests/oracle/record_random_terms.py write <dir>
docker run --rm -v <dir>:/w --entrypoint sh <image-id> /w/run.sh /w
python tests/oracle/record_random_terms.py record <dir> <image-id>
```

## Running tests

To run the testsuite of UPLC, use `pytest`. The crypto libraries must load (see
above); set `PYSECP_SO` if libsecp256k1 is not on the default search path.
```
pytest
```

`benchmarks/cek_max_budget.py` times the CEK machine on scripts that spend a
whole transaction's budget (10,000,000,000 CPU, 14,000,000 memory), with the
iteration counts and budgets recorded from the Haskell `uplc`
(`tests/golden/max_budget.golden.json`, checked by `tests/test_max_budget.py`).
It is not part of the test suite:
```
python benchmarks/cek_max_budget.py --reps 20
```

`benchmarks/cek_timing_gate.py` times the six workloads of vibe-node's CEK
timing gate (`tests/oracle/cek_timing_gate_cases.py`) at the devnet's
`maxTxExUnits` (10,000,000,000 CPU, 140,000,000 memory), through the ledger
path the gate times (`deserialise_script`, then `evaluate_script_restricting`
at protocol versions 10 and 11), and prints the median and p99 per workload;
`--profile FILE` runs each workload once under cProfile instead.
`tests/test_cek_timing_gate.py` checks the exact budgets against the Haskell
golden of that gate (`tests/golden/cek_timing_gate_m7.5.6.golden.json`):
```
python benchmarks/cek_timing_gate.py --reps 100
```


## Scope and Contributions
This is a side product of the development of a pythonic smart contract language for the Cardano blockchain
and hence much tailored to the needs of that development.

Most likely it *can* do what you would like to do but its not properly documented. Please do reach out via Discord or GitHub issue if you think this tool could be of use to you.

Contributions are very welcome.
