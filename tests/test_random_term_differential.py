"""The random-term differential: this fork's CEK against the plutus 1.71.0.0 ``uplc``.

``tests/golden/random_terms.golden.json`` holds a seeded Hypothesis corpus of
closed terms (``tests/oracle/random_term_cases.py``: the fork's own strategies
from ``tests/test_roundtrips.py`` plus type-directed applications of every
builtin, ``case``/``constr``, ``delay``/``force`` and ``error``) and what the
Haskell ``uplc evaluate`` gives for each under builtin semantics variant G with
cost model E (``tests/oracle/record_random_terms.py``, run in the oracle
sidecar image named in the golden): the result or the error class, and the
exact counting budget; and, at a seeded restricting limit, the outcome and the
remaining budget.

This is what plutus-conformance's ``haskell/Spec.hs`` checks for the corpus
(``mkCekEvaluator runCekNoEmit``: counting mode, variant G, cost model E,
``defaultCaserBuiltinFor newestPV``), on terms nobody wrote by hand. Every
program reaches the machine through the flat decoder, as a script does on
chain. No sidecar is needed here.
"""

from __future__ import annotations

import collections
import dataclasses
import hashlib
import json
import re
import sys
from pathlib import Path

import cbor2
import pytest

from uplc.alpha_eq import eq_term
from uplc.ast import (
    AST,
    BuiltIn,
    BuiltInFun,
    Case,
    Constr,
    Delay,
    Error,
    Force,
    Program,
)
from uplc.cost_model import (
    Budget,
    CekOp,
    ConstantCost,
    default_builtin_cost_model_for_testing,
    default_cek_machine_cost_model_for_testing,
)
from uplc.flat_encoder import encode_program
from uplc.machine import Machine
from uplc.semantics import NEWEST_SEMANTICS_VARIANT, BuiltinCaser
from uplc.tools import parse, unflatten
from uplc.util import NodeVisitor

sys.path.insert(0, str(Path(__file__).parent / "oracle"))
from record_random_terms import normalize_text  # noqa: E402

TESTS = Path(__file__).parent
GOLDEN = json.loads((TESTS / "golden" / "random_terms.golden.json").read_text())
CASES = GOLDEN["cases"]
UNLIMITED = Budget(cpu=1 << 256, memory=1 << 256)


def _machine(budget: Budget = UNLIMITED, cek_costs=None) -> Machine:
    """``uplc evaluate``: cost model E, variant G."""
    return Machine(
        budget,
        cek_costs or default_cek_machine_cost_model_for_testing(),
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )


def _program(entry: dict) -> Program:
    if "flat" in entry:
        return unflatten(cbor2.dumps(bytes.fromhex(entry["flat"])), strict=True)
    return parse(entry["text"])


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _same_result(program: Program, value: AST, expected: dict) -> bool:
    if "result_flat_sha256" in expected:
        flat = encode_program(Program(program.version, value))
        return _sha(flat) == expected["result_flat_sha256"]
    # No flat encoding (a BLS12-381 value in the result): compare the text, then
    # up to alpha-equivalence (``eqTermM``) through the parser. Builtin names
    # compare as the parser reads them, without case: this fork prints
    # ``bls12_381_G1_Add`` where Haskell prints ``bls12_381_G1_add`` (text only;
    # held in vibe-node's milestones, owner M7.5.1).
    ours = _builtin_names_folded(normalize_text(value.dumps()))
    theirs_text = _builtin_names_folded(expected["result_text"])
    if ours == theirs_text:
        return True
    if "bls12_381_mlresult" in theirs_text:
        # Haskell prints a Miller-loop result as ``<opaque>``; there is nothing more to compare.
        return False
    version = ".".join(map(str, program.version))
    theirs = parse(f"(program {version} {expected['result_text']})")
    return eq_term(value, theirs.term)


def _builtin_names_folded(text: str) -> str:
    return re.sub(
        r"\(builtin (\w+)\)", lambda m: f"(builtin {m.group(1).lower()})", text
    )


def check_counting(program: Program, expected: dict, machine: Machine) -> list:
    """Disagreements of a counting run with Haskell's (empty when they agree)."""
    r = machine.eval(program)
    out = []
    if expected["kind"] == "ok":
        if r.failed:
            return [f"Haskell evaluates, uplc fails with {type(r.result).__name__}"]
        if not _same_result(program, r.result, expected):
            out.append(f"result differs: {r.result.dumps()[:300]}")
    else:
        if not r.failed:
            return [
                f"Haskell fails with {expected['error']}, uplc gives {r.result.dumps()[:300]}"
            ]
        if type(r.result).__name__ != expected["error"]:
            out.append(f"error {type(r.result).__name__}, Haskell {expected['error']}")
    if (r.cost.cpu, r.cost.memory) != (expected["cpu"], expected["mem"]):
        out.append(
            f"budget ({r.cost.cpu}, {r.cost.memory}), Haskell ({expected['cpu']}, {expected['mem']})"
        )
    return out


def check_restricting(program: Program, expected: dict, cek_costs=None) -> list:
    limit = Budget(expected["cpu_limit"], expected["mem_limit"])
    r = _machine(limit, cek_costs).eval(program)
    if expected["kind"] == "ok":
        if r.failed:
            return [
                f"Haskell evaluates within the limit, uplc fails with {type(r.result).__name__}"
            ]
        remaining = [limit.cpu - r.cost.cpu, limit.memory - r.cost.memory]
        if remaining != expected["remaining"]:
            return [f"remaining {remaining}, Haskell {expected['remaining']}"]
        return []
    if not r.failed:
        return [
            f"Haskell fails with {expected['error']} within the limit, uplc evaluates"
        ]
    if type(r.result).__name__ != expected["error"]:
        return [f"error {type(r.result).__name__}, Haskell {expected['error']}"]
    if "remaining" in expected:
        rem = r.result.remaining
        if [rem.cpu, rem.memory] != expected["remaining"]:
            return [
                f"remaining {[rem.cpu, rem.memory]}, Haskell {expected['remaining']}"
            ]
    return []


@pytest.mark.parametrize("case", sorted(CASES), ids=str)
def test_random_term_against_haskell(case: str):
    entry = CASES[case]
    program = _program(entry)
    problems = []
    if "counting" in entry:
        problems += check_counting(program, entry["counting"], _machine())
    problems += check_restricting(program, entry["restricting"])
    assert not problems, (case, problems)


# --- coverage of the corpus --------------------------------------------------------------


class _Kinds(NodeVisitor):
    def __init__(self):
        self.builtins = set()
        self.nodes = set()

    def generic_visit(self, node):
        self.nodes.add(type(node).__name__)
        if isinstance(node, BuiltIn):
            self.builtins.add(node.builtin)
        super().generic_visit(node)


def test_golden_is_pinned_to_the_image_and_seed():
    assert GOLDEN["image"].startswith("sha256:")
    assert isinstance(GOLDEN["seed"], int)
    assert len(CASES) >= 1000


def test_corpus_covers_every_builtin_and_the_term_paths():
    """Every builtin is applied in a term Haskell evaluates; every node kind and error class occurs."""
    ok_by_builtin = collections.Counter()
    kinds = _Kinds()
    errors = set()
    for case, entry in CASES.items():
        program = _program(entry)
        kinds.visit(program.term)
        c = entry.get("counting", {})
        if c.get("kind") == "fail":
            errors.add(c["error"])
        group = case.split("/")[0]
        if group.startswith("builtin-") and c.get("kind") == "ok":
            ok_by_builtin[group[len("builtin-") :]] += 1
    assert kinds.builtins == set(BuiltInFun)
    for node in (Case, Constr, Delay, Force, Error):
        assert node.__name__ in kinds.nodes, node
    # Every builtin's group has a term Haskell evaluates to a value.
    assert set(ok_by_builtin) == {f.name for f in BuiltInFun}, sorted(
        {f.name for f in BuiltInFun} - set(ok_by_builtin)
    )
    # The structural and operational failures the corpus reaches.
    for cls in (
        "CekEvaluationFailure",
        "CekCaseBuiltinError",
        "NonPolymorphicInstantiationMachineError",
        "NonFunctionalApplicationMachineError",
        "NonConstrScrutinizedMachineError",
        "MissingCaseBranchMachineError",
        "BuiltinTermArgumentExpectedMachineError",
        "UnexpectedBuiltinTermArgumentMachineError",
        "UnliftingMachineError",
    ):
        assert cls in errors, cls
    # The size-dependent costs are reached with sizes far apart (the ``sizes`` group).
    assert sum(c.startswith("sizes/") for c in CASES) >= 200
    restricting = collections.Counter(
        e["restricting"].get("error", e["restricting"]["kind"]) for e in CASES.values()
    )
    assert restricting["CekOutOfExError"] > 100 and restricting["ok"] > 100, restricting


# --- mutation checks: the differential catches a broken machine ---------------------------


def _first_disagreement(mutated: Machine, group_prefix: str = ""):
    """The first case (in order) on which ``mutated`` disagrees with Haskell's counting run."""
    for case in sorted(CASES):
        entry = CASES[case]
        if case.startswith(group_prefix) and "counting" in entry:
            if check_counting(_program(entry), entry["counting"], mutated):
                return case
    return None


@pytest.mark.parametrize("op", list(CekOp), ids=lambda op: op.name)
@pytest.mark.parametrize("dimension", ["cpu", "memory"])
def test_mutated_step_cost_is_caught(op: CekOp, dimension: str):
    """One more unit for one step kind (or the startup cost) is seen in some budget."""
    base = default_cek_machine_cost_model_for_testing()
    table = dict(getattr(base, dimension))
    table[op] = ConstantCost(table[op].constant + 1)
    # A copy: the default model is shared by every machine of this process.
    costs = dataclasses.replace(base, **{dimension: table})
    assert _first_disagreement(_machine(cek_costs=costs)) is not None
    assert (
        getattr(default_cek_machine_cost_model_for_testing(), dimension)[op]
        != table[op]
    )


@pytest.mark.parametrize(
    "fun", [BuiltInFun.DivideInteger, BuiltInFun.QuotientInteger], ids=lambda f: f.name
)
def test_mutated_subtracted_sizes_memory_is_caught(fun: BuiltInFun):
    """A constant memory cost in place of ``subtracted_sizes`` is seen (``sizes`` group)."""
    base = default_builtin_cost_model_for_testing()
    memory = dict(base.memory)
    memory[fun] = ConstantCost(1)
    costs = dataclasses.replace(base, memory=memory)
    m = Machine(
        UNLIMITED,
        default_cek_machine_cost_model_for_testing(),
        costs,
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
    )
    assert _first_disagreement(m, "sizes/") is not None


def test_mutated_builtin_semantics_is_caught(monkeypatch):
    from uplc import ast as uplc_ast

    original = uplc_ast.BuiltInFunEvalMap[BuiltInFun.LessThanInteger]

    def flipped(x, y):
        return original(y, x)

    flipped.arg_types = original.arg_types
    monkeypatch.setitem(uplc_ast.BuiltInFunEvalMap, BuiltInFun.LessThanInteger, flipped)
    assert _first_disagreement(_machine(), "builtin-LessThanInteger/") is not None


def test_mutated_caser_is_caught():
    """``unavailableCaserBuiltin`` (before van Rossem) in place of ``newestPV``'s caser."""
    m = Machine(
        UNLIMITED,
        default_cek_machine_cost_model_for_testing(),
        default_builtin_cost_model_for_testing(),
        semantics_variant=NEWEST_SEMANTICS_VARIANT,
        builtin_caser=BuiltinCaser.UNAVAILABLE,
    )
    assert _first_disagreement(m, "case/") is not None


def test_mutated_slippage_is_caught():
    """Spending every step (slippage 1) moves the out-of-budget point Haskell reports."""
    n = 0
    for case in sorted(CASES):
        expected = CASES[case]["restricting"]
        if expected.get("error") != "CekOutOfExError":
            continue
        limit = Budget(expected["cpu_limit"], expected["mem_limit"])
        m = Machine(
            limit,
            default_cek_machine_cost_model_for_testing(),
            default_builtin_cost_model_for_testing(),
            semantics_variant=NEWEST_SEMANTICS_VARIANT,
            slippage=1,
        )
        r = m.eval(_program(CASES[case]))
        rem = getattr(r.result, "remaining", None)
        if rem is None or [rem.cpu, rem.memory] != expected.get("remaining"):
            n += 1
    assert n > 0
