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

### Secp256k1

If you want to use the builtin functions for verification of ECDSA and Schnorr signatures,
follow the instructions to install `libsecp256k1` with schnorr support enabled. We provide a script to do this for you on Linux and MacOS.

```bash
curl -sSL https://raw.githubusercontent.com/OpShin/uplc/refs/heads/master/install_secp256k1.sh | bash
```


This makes sure that the exact same version is used that is used in the `cardano-node`.
Then, install the python bindings for `secp256k1` with

```bash
pip install python-secp256k1-cardano
```

## Usage

This tool may be used to parse, reformat (/dump), evaluate or build contract artifacts from UPLC code.

```bash
# Check validity of a source file
uplc parse examples/fibonacci.uplc

# Dump a source file in either the official plutus or legacy aiken dialect
uplc dump examples/fibonacci.uplc --dialect plutus --unique-varnames
uplc dump examples/fibonacci.uplc --dialect legacy-aiken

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
free variable fails with `FreeVariableError` before evaluation (the ledger's
scope check), with zero cost. The result term is discharged when
`result` is first read; `value` holds the machine value.

## Running tests

To run the testsuite of UPLC, use `pytest`.
```
pytest
```


## Scope and Contributions
This is a side product of the development of a pythonic smart contract language for the Cardano blockchain
and hence much tailored to the needs of that development.

Most likely it *can* do what you would like to do but its not properly documented. Please do reach out via Discord or GitHub issue if you think this tool could be of use to you.

Contributions are very welcome.
