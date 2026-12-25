# Where uplc differs from plutus 1.71.0.0

This page lists every known behaviour of this fork that differs from the
Haskell implementation it ports: plutus-core and plutus-ledger-api
1.71.0.0, the versions cardano-node 11.2.4 links. A Cardano node agrees with
the Haskell node only if every script it evaluates gets the same verdict and
budget as Haskell gives it. A difference a node can reach could therefore
fork the chain. Each entry gives:

* the Haskell reference (module, function, file and line in plutus 1.71.0.0);
* the uplc entry point that behaves differently;
* **reachable from the ledger path: yes or no**, with the evidence.

## The ledger path

"The ledger path" is the set of entry points that port what a node calls.
Nothing else in uplc promises Haskell's ledger behaviour.

| uplc | Haskell (plutus-ledger-api 1.71.0.0) |
|---|---|
| `uplc.ledger_api.serialised_script.deserialise_script` | `PlutusLedgerApi.Common.SerialisedScript.deserialiseScript` (SerialisedScript.hs:254) |
| `uplc.ledger_api.evaluation_context.mk_evaluation_context` | `PlutusLedgerApi.V{1,2,3,4}.EvaluationContext.mkEvaluationContext` |
| `uplc.ledger_api.eval.evaluate_script_restricting` | `PlutusLedgerApi.Common.Eval.evaluateScriptRestricting` (Eval.hs:270) |
| `uplc.ledger_api.eval.evaluate_script_counting` | `PlutusLedgerApi.Common.Eval.evaluateScriptCounting` (Eval.hs:298) |
| `str()` / `.show()` of `uplc.ledger_api.eval.EvaluationError` and of `ScriptDecodeError` | the derived `Show` instances the ledger quotes in `PlutusFailure` |

`uplc.tools.unflatten(x, ledger_language=..., protocol_version=...)` calls
`deserialise_script` and is part of the ledger path too. Without those two
arguments it is general tooling (entries 2 and 3).

Everything else is **general tooling**: `uplc.tools.eval`,
`uplc.tools.unflatten` without a ledger language, `uplc.tools.compile`,
`uplc.machine.Machine.eval` called directly, `uplc.machine.compile_term`,
`uplc.flat_decoder.decode_program`, and the `uplc` command line. The tooling
may be stricter or looser than Haskell, as the entries below record. A node
must not call it. vibe-node has a test that fails if its sources import it.

`tests/test_ledger_path_divergences.py` pins both sides of entries 1 to 3.
The ledger path gives Haskell's answer, and the tooling gives the answer
described here. If either side changes, the test fails, and this page has
to be updated in the same change.

## Summary

| # | Divergence | Entry point | Reachable from the ledger path |
|---|---|---|---|
| 1 | Scope check covers the whole term, before evaluation | `uplc.tools.eval`, `Machine.eval`, `compile_term` | no |
| 2 | Non-strict `unflatten` accepts what `deserialiseScript` rejects (and the reverse) | `uplc.tools.unflatten(x)` | no |
| 3 | Strict `unflatten` skips the ledger's language, version and remainder rules | `uplc.tools.unflatten(x, strict=True)` | no |
| 4 | `tools.eval` defaults are not the ledger's machine parameters | `uplc.tools.eval` | no |
| 5 | The optimiser has no counterpart on the node path | `uplc.tools.compile` | no |
| 6 | The command line uses the tooling | `python -m uplc` | no |
| 7 | Flat `DecodeException` text inside `CBORDeserialiseError` | `deserialise_script` | yes, text only |
| 8 | `Pretty EvaluationError` of `CekError` uses the readable view | `EvaluationError.pretty()` | the method yes, the ledger never calls it |
| 9 | Builtin failure logs are not emitted in `Verbose` mode | `evaluate_script_*` with `VerboseMode.Verbose` | yes, logs only |
| 10 | A Python exception propagates where Haskell would report `PanicMachineError` | `evaluate_script_*`, `Machine.eval` | only through a bug |
| 11 | Error-text size and rendering cost | `EvaluationError.show()` | yes: same text, cost of rendering |
| 12 | Printer: unported parts and limits of the evidence | `uplc.pretty` | yes, text only, no known difference |
| 13 | `check_scope` on hand-built terms reports `FreeIndex 0` | `uplc.ledger_api.eval.check_scope` | no |
| 14 | Legacy bound-state and forced-builtin terms | `compile_term` | no |

No entry changes a verdict or a budget on the ledger path. Entries 7, 9, 11
and 12 concern text or logs that the ledger path produces. They are listed
because a node sends that text to clients: the `PlutusFailure` in a rejected
transaction's N2C `ApplyTxErr`.

---

## 1. Scope check: the tooling checks the whole term, before evaluation

**Haskell reference:**
`UntypedPlutusCore.Check.Scope.checkScope`
(untyped-plutus-core/src/UntypedPlutusCore/Check/Scope.hs). The ledger calls
it from `mkTermToEvaluate` (plutus-ledger-api Common/Eval.hs:131), and a
failure is `DeBruijnError (FreeIndex i)`. `checkScope` descends only into
`Var`, `LamAbs`, `Apply`, `Force` and `Delay` (`_ -> pure ()` for everything
else). A free variable inside a `constr` field or a `case` branch therefore
passes the check. The machine fails on it only if evaluation reaches it, with
`OpenTermEvaluatedMachineError` (Cek/Internal.hs:1085) and the budget spent
up to that point.

**uplc entry point:** `uplc.machine.compile_term(term)` with the default
`free_names="error"`, which `Machine.eval(program)` and `uplc.tools.eval` use.
It rejects a free variable anywhere in the term, including `constr` fields
and `case` branches. The result is a `FreeVariableError` with zero cost,
before the machine starts. For a named textual program this is what the
`uplc` executable does (`deBruijnTerm`, UntypedPlutusCore/DeBruijn.hs:46).
It is stricter than the ledger.

**Reachable from the ledger path: no.**
`uplc.ledger_api.eval.mk_term_to_evaluate` runs `check_scope`, a port of
`checkScope` that descends into the same five constructors. `evaluate_term`
then calls `Machine.eval(program, free_names="keep")`, so a free variable
that `checkScope` does not see stays in the term, and the machine fails on
it as Haskell's does. Pinned by
`tests/test_ledger_path_divergences.py::test_scope_check_*`:

* a free variable in an untaken `case` branch evaluates successfully on the
  ledger path, and fails with zero cost in `tools.eval`;
* a free variable in a `constr` field is `CekError`
  (`OpenTermEvaluatedMachineError`, `Caused by: i!3`) on the ledger path,
  not `DeBruijnError`. With a budget below the machine's startup cost, the
  same script runs out of budget instead, which shows that the machine ran;
* a free variable under `delay` is `DeBruijnError (FreeIndex 1)` with no
  logs, even with a one-unit budget, because the check runs before the
  machine starts.

The Haskell side of these cases (`v3_free_top`, `v3_free_under_lambda`,
`v3_free_in_constr_reached`, `v3_free_in_constr_unreached` in
`tests/oracle/ledger_api_cases.py`) was run against plutus-ledger-api
1.71.0.0 during the review of PR #18, with no mismatch. The frozen golden
`tests/golden/ledger_api_1.71.0.0.golden.json`, recorded from the vibe-node
ledger oracle (cardano-node 11.2.4's libraries), pins them
(`tests/test_ledger_api_golden.py`).

## 2. Non-strict `unflatten` accepts and rejects different scripts

**Haskell reference:** `deserialiseScript` (SerialisedScript.hs:254) with
`scriptCBORDecoder` (SerialisedScript.hs:199). The CBOR layer is cborg's
`decodeBytes`, which takes one definite-length bytestring only. The flat layer
is `unflatWith`, with the per-(language, protocol version) checks on
builtins, constant type sizes and `constr` arity. Bytes after the CBOR
bytestring are a `RemainderError` from PlutusV3 on. Unbound de Bruijn indices
decode; they fail later, in `checkScope` (phase 2).

**uplc entry point:** `uplc.tools.unflatten(x)` (the default, `strict=False`).
It unwraps with `cbor2.loads`, which differs from the ledger in these ways:

* it accepts an indefinite-length outer bytestring (`5f ... ff`), which
  Haskell rejects with
  `CBORDeserialiseError (DeserialiseFailureInfo {dfOffset = 0, dfReason = ExpectedBytes})`;
* it ignores bytes after the CBOR item, and bytes after the flat program's
  filler, for every language;
* it fails on an unbound de Bruijn index at decode time (`FreeVariableError`),
  where Haskell decodes the script and fails in phase 2 with `DeBruijnError`;
* it makes no builtin, constant-size or `constr`-arity checks;
* its failure offset is always 0, with cbor2's message.

So it is looser than Haskell on the CBOR layer and stricter on free
variables.

**Reachable from the ledger path: no.** `deserialise_script` does not call
`unflatten`. It uses its own cborg port, `_cbor_bytes`, and
`decode_program(..., allow_free=True)` with the ledger's checks. Pinned by
`tests/test_ledger_path_divergences.py::test_indefinite_outer_bytestring_*`
and `::test_free_index_decodes_on_the_ledger_path`. The full CBOR-layer table,
checked against plutus-ledger-api 1.71.0.0 itself, is
`tests/test_ledger_api_eval.py::test_cbor_layer_matches_haskell`.

## 3. Strict `unflatten` skips the ledger's language, version and remainder rules

**Haskell reference:** as entry 2.

**uplc entry point:** `uplc.tools.unflatten(x, strict=True)`. Its CBOR layer
is the ledger's (it shares `_cbor_bytes`). It still differs from the ledger:

* it rejects bytes after the CBOR bytestring for every language, where
  `deserialiseScript` allows them for PlutusV1 and PlutusV2;
* it fails on unbound indices at decode time (as entry 2);
* it checks no (language, protocol version) availability. Its
  `check_builtins=True` uses the generic `BuiltinVersionEnforcer`, keyed on
  the program version, not on `builtinsAvailableIn ll pv`.

**Reachable from the ledger path: no**, for the same reason as entry 2.
Pinned by `tests/test_ledger_path_divergences.py::test_strict_unflatten_rejects_a_v1_remainder`.

## 4. `tools.eval` defaults are not the ledger's machine parameters

**Haskell reference:** `evaluateScriptRestricting` / `evaluateScriptCounting`
(Eval.hs:270, :298): `toMachineParameters pv plcVersion ectx` picks the
semantics variant, the cost models and the `case`-on-builtins behaviour from
the evaluation context and the protocol version. `mkTermToEvaluate` checks
that the Plutus Core version is available
(`PlutusCoreLanguageNotAvailableError`), and `processLogsAndErrors`
(Eval.hs:313) makes a PlutusV3+ script that does not return `()` an
`InvalidReturnValue`.

**uplc entry point:** `uplc.tools.eval(program)`. By default it uses
semantics variant C, the bundled PlutusV3 cost models, `default_budget()`,
and the builtin caser of the newest protocol version. It wraps a bare term
as program 1.1.0. It makes no Plutus Core version check and no
return-value check.

**Reachable from the ledger path: no.** `evaluate_term` builds the `Machine`
itself, from `to_machine_parameters`, and `evaluate_script_*` apply both
checks. `tests/test_ledger_api_eval.py` pins the checks:
`test_v3_must_return_unit` and `test_plc_version_checked_in_phase_two`.

## 5. The optimiser has no counterpart on the node path

**Haskell reference:** none on the node path. The ledger evaluates the
script bytes it is given and never optimises them.

**uplc entry point:** `uplc.tools.compile` and `uplc.optimizer.*` (constant
folding, force/delay removal, inlining, deduplication). These rewrite a
program, and the rewritten program can have a different budget.

**Reachable from the ledger path: no.** No ledger-path module imports
`uplc.optimizer` or `uplc.tools.compile`.

The property tests in `tests/test_roundtrips.py` check that a rewrite does
not change what a program does. Both programs are evaluated. A function
result is applied to `(con unit ())` and a delay is forced, and the fields of
two `constr` results with the same tag are checked the same way. The values
left are compared up to alpha-equivalence, with `uplc.alpha_eq.eq_term`, a
port of `eqTermM` (UntypedPlutusCore/Core/Instance/Eq.hs), the `==` that
`PlutusConformance.Common.compareAlphaEq` uses on evaluation results. Results
need not be alpha-equivalent as terms. The constant folder can simplify a body
under a lambda, so `(constr 0 (lam _ (case (con unit ()) (con unit ()))))`
becomes `(constr 0 (lam _ (con unit ())))`, and the two results behave the
same.

## 6. The command line uses the tooling

**Haskell reference:** the `uplc` executable of plutus-executables 1.71.0.0.

**uplc entry point:** `python -m uplc` (`uplc/__main__.py`). It decodes flat
input with the non-strict `unflatten` (entry 2) and evaluates with
`tools.eval` (entries 1 and 4).

**Reachable from the ledger path: no.** No library module imports
`uplc.__main__`.

## 7. Flat `DecodeException` text inside `CBORDeserialiseError` is not reproduced

**Haskell reference:** `Codec.Extras.SerialiseViaFlat.decodeViaFlatWith`
(plutus-core/src/Codec/Extras/SerialiseViaFlat.hs:28-32):
`fromRightM (fail . show) $ Flat.unflatWith decoder bs`. `show` of the flat
`DecodeException` includes its `Env`, which holds raw `Ptr Word8` memory
addresses. The text becomes cborg's failure message (`OtherReason`), so
Haskell's own text differs from one run of the node to the next.

**uplc entry point:** `deserialise_script` (and the strict `unflatten`).
`OtherReason` carries the flat decoder's message only. The constructor, the
offset and the message are exact (the `BadEncoding` messages, including
dWord64's `wordErr`, were checked against plutus-ledger-api 1.71.0.0).

**Reachable from the ledger path: yes, as text only.** The verdict (a
`CBORDeserialiseError`) and the offset are exact. The text could reach a node
client only inside a `PlutusFailure`, through `CodecError`
(`withRunnablePlutusWithContext`, cardano-ledger-core
Cardano/Ledger/Plutus/Evaluate.hs:169-172). From Babbage on, a malformed
script is a phase-1 failure first: `validateScriptsWellFormed`
(cardano-ledger Babbage/Rules/Utxow.hs:249) fails with
`MalformedScriptWitnesses` or `MalformedReferenceScripts`, which carry script
hashes and no text. Even where the text is reachable, Haskell's text cannot
be matched byte for byte, because it contains pointers. The golden test
compares it with the `Env` normalised.

## 8. `Pretty EvaluationError` of `CekError` uses the readable view

**Haskell reference:** `instance Pretty EvaluationError`
(plutus-ledger-api Common/Eval.hs:78-79): `pretty (CekError e) = prettyClassic e`.

**uplc entry point:** `uplc.ledger_api.eval.CekError.pretty()`, which renders
the readable view (what `show` uses).

**Reachable from the ledger path: the method is, but the ledger never calls
it.** cardano-ledger quotes `show e` (`explainPlutusEvaluationError`,
cardano-ledger-core Plutus/Evaluate.hs:406-419). `show` matches Haskell
character for character on the 82 programs of
`cek_error_show_1.71.0.0.golden.json` (`tests/test_cek_error_show.py`). That
golden was recorded with `uplc evaluate -i <textual .uplc>`, so its causes
print variables as `Name`s with uniques (`f-0`). The ledger path prints them
as `NamedDeBruijn`s (`i!<index>`), which `ledger_api_1.71.0.0.golden.json`
pins on three evaluate cases; see entry 12. A node must use `str()` or `.show()`, never `.pretty()`.

## 9. Builtin failure logs are not emitted in `Verbose` mode

**Haskell reference:** Cek/Internal.hs:1068-1072. When a builtin fails with
`BuiltinFailure logs err`, the machine first emits `logs` (the builtin's
`fail` messages) through the emitter, then fails. It also emits `logs` on
`BuiltinSuccessWithLogs` (:1068-1070), but no plutus-core 1.71.0.0 builtin
returns that result (only Ck.hs and the transforms construct it), so nothing
observable differs there.

**uplc entry point:** `evaluate_script_*` with `VerboseMode.Verbose`. The
machine collects `trace` output only.

**Reachable from the ledger path: yes, as log output only.** The verdict and
the budget do not depend on the logs. cardano-ledger validates with
`P.Quiet` (`runPlutusScriptWithLogs`, Plutus/Evaluate.hs:376-381) and uses
`P.Verbose` only in its debugging entry points (Plutus/Evaluate.hs:361, :369),
which no consensus rule calls. A follow-up card is proposed to emit these
logs.

## 10. A Python exception propagates where Haskell would report `PanicMachineError`

**Haskell reference:** the `catchError` of `CekM`
(Cek/Internal.hs:575-607). It turns an `IOError`, `ErrorCall`,
`ArithException` or `ArrayException` raised inside a guarded computation into
`StructuralError (PanicMachineError (displayException err))`. Its own comment
calls this a debugging aid for bugs, not a safety measure.

**uplc entry point:** `Machine.eval` and so `evaluate_script_*`. Only a
`CekEvaluationException` becomes a failed result. Builtins signal failure
with `BuiltinEvaluationFailure`, `ArithmeticError`, `ValueError` or
`IndexError`, and those become `CekEvaluationFailure`
(`_BUILTIN_FAILURES`, machine.py). Any other Python exception (`TypeError`,
`AttributeError`, ...) is a bug in uplc, and it propagates out of the call.
It never becomes a script verdict.

**Reachable from the ledger path: only through a bug**, in uplc or, on the
Haskell side, in plutus. A node must treat such an exception as an internal
error: it must not record the script as failed.

## 11. Error-text size and rendering cost

**Haskell reference:** `show` of `CekEvaluationException`
(`render . prettyPlcReadable`, PlutusCore/Evaluation/ErrorWithCause.hs) puts
the cause term into the text. prettyprinter indents each nesting level, so
the text of a deeply nested cause grows quadratically with its depth. In
cardano-ledger the text is a lazy field (`ScriptFailure`'s
`scriptFailureMessage`, Plutus/Evaluate.hs:146-149). It is built only when
something consumes it, such as the encoder of a rejected transaction's
`ApplyTxErr`. Block validation never forces it. On the N2N transaction
path, the mempool forces it only when tracing asks for it:
`TraceMempoolRejectedTx` adds `err` at `DDetailed` and above
(ouroboros-consensus tracing/Ouroboros/Consensus/Tracing/Consensus.hs:1197-1201).

**uplc entry point:** `EvaluationError.show()` / `str()`. The text is the
same as Haskell's (the `deep_*` goldens pin the layout of deep nesting). It
is computed only when `show()` is called. The verdict is available first.

**Reachable from the ledger path: yes. The text is the same, and the cost is
the node's to manage.** Measured on the local machine: a PlutusV3 script
`force (\_ -> delay^n 1)` fails with `NonPolymorphicInstantiation` and the
lambda as the cause.

| depth n | script bytes | evaluate | `show()` | text length |
|---|---|---|---|---|
| 1,000 | 510 | 0.0005 s | 0.007 s | 1.5 M characters |
| 5,000 | 2,510 | 0.0022 s | 0.037 s | 37.6 M characters |
| 20,000 | 10,010 | 0.0075 s | 0.44 s | 600 M characters |

A node must never render the text on the block-validation path or on the
N2N transaction path, where Haskell does not force it at the default trace
detail. It renders the text only when it encodes the text for a client (or,
like Haskell, for a detailed mempool trace, if one is ever added).

## 12. Printer: unported parts and the limits of the evidence

**Haskell reference:** prettyprinter 1.7.2 (`Prettyprinter.Internal`,
`layoutSmart`) and prettyprinter-configurable 1.36.0.0, as
`uplc/pretty/doc.py` and `uplc/pretty/readable.py` list them.

**uplc entry point:** `uplc.pretty`. Annotations and `WithPageWidth` are not
ported, because no Plutus error text uses them. The layout is checked
against Haskell on:

* the 82 programs of `cek_error_show_1.71.0.0.golden.json`, which cover
  every machine and user error, every constant type, escapes, Unicode, lines
  past 80 columns, deep nesting and `case` on builtins;
* the 47 batch-6 builtin texts;
* deep results up to depth 5,000.

All of these goldens print variables as `Name`s with uniques (`f-0`),
because they were recorded from textual programs (`uplc evaluate -i`,
`tests/oracle/record_cek_error_show.py`). The ledger path decodes flat
scripts, so its causes print variables as `NamedDeBruijn`s, `i!<index>`
(`_NamedDeBruijn` in `uplc/pretty/readable.py`). That form follows
Haskell's `PrettyBy config NamedDeBruijn` (plutus-core
PlutusCore/DeBruijn/Internal.hs:162-165, `toPrintedName txt <> "!" <> ix`,
with the `fakeNameDeBruijn` name `i`). `tests/golden/ledger_api_1.71.0.0.golden.json`,
recorded from the vibe-node ledger oracle, pins it on three evaluate cases
(`v3_closure_cause`, `v3_force_lambda`, `v3_free_in_constr_reached`), and
the fork's own tests (`test_ledger_api_eval.py`,
`test_ledger_path_divergences.py`, `test_cek_error_show.py`) assert it too.
Layouts of deeper `NamedDeBruijn` causes than those three are covered only
through the `Name` goldens above.

No difference is known. Inputs outside that coverage are untested, not
known to agree.

**Reachable from the ledger path: yes, as text only.** The printer
produces the `CekError` text (entry 11). It never affects a verdict or a
budget.

## 13. `check_scope` on hand-built terms reports `FreeIndex 0`

**Haskell reference:** `checkScope` reports `FreeIndex i` with the variable's
own index.

**uplc entry point:** `uplc.ledger_api.eval.check_scope`. uplc's terms carry
names, not indices. The flat decoder names an unbound index `free_<i>`, and
`check_scope` reads `i` back from that name. For a variable whose name does
not have that form (a term built by hand), it reports `FreeIndex 0`.

**Reachable from the ledger path: no.** `mk_term_to_evaluate` only sees
programs from `deserialise_script`, whose decoder names every unbound index
`free_<i>`, applied to `Data` constants, which hold no variables.
`tests/test_ledger_path_divergences.py::test_scope_check_under_delay_reports_the_index`
pins the decoded case, and `test_v1_api_fails_at_scope_checking` in
`tests/test_ledger_api_eval.py` pins the ported Haskell cases.

## 14. Legacy bound-state and forced-builtin terms

**Haskell reference:** none. Haskell's terms have no such forms.

**uplc entry point:** `compile_term`. A `BoundStateLambda` / `BoundStateDelay`
that carries a non-empty state is substituted at compile time, and a legacy
`ForcedBuiltIn` that carries arguments is compiled as its term, so it costs
its own steps.

**Reachable from the ledger path: no.** The flat decoder builds only
`Lambda` and `Delay` with an empty state and plain `BuiltIn` terms, and the
ledger path evaluates only decoded programs.
