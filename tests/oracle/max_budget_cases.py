"""Scripts that spend a whole transaction's ex-units budget (vibe-node m7.5.6).

vibe-node's timing gate (Haskell 11.2.4 drops a transaction whose validation
takes longer than the 1 s mempool soft timeout, so a worst-case transaction
must validate in at most 250 ms) needs the CEK machine timed on scripts that
spend the most a transaction may spend. Each workload is a countdown loop of
``n`` iterations, applied to its context argument ``I 0`` as the ledger
applies a script (``mkTermToEvaluate``,
``PlutusLedgerApi/Common/Eval.hs``):

``loop``
    The loop alone: CEK machine steps and cheap integer builtins. Machine-step
    bound; it runs out of memory budget first.
``sha2-10KiB``, ``ed25519``, ``bls-miller-loop``
    The loop calling an expensive builtin each iteration (``sha2_256`` over
    10 KiB, one ``verifyEd25519Signature``, two BLS12-381 uncompressions and a
    Miller loop). Builtin bound.

``n`` is the largest iteration count whose budget, as the Haskell ``uplc``
(plutus 1.71.0.0, variant G, cost model E) counts it, fits
:data:`TX_BUDGET`. ``tests/oracle/record_max_budget.py`` fits it and records
the Haskell budgets in ``tests/golden/max_budget.golden.json``;
``tests/test_max_budget.py`` checks uplc against them and
``benchmarks/cek_max_budget.py`` times uplc on them.
"""

from __future__ import annotations

from typing import Dict

from uplc.ast import Program
from uplc.tools import parse

#: A whole transaction's ex-units, (cpu, memory): the budget of vibe-node's
#: m7.5.0 feasibility benchmark (the Alonzo genesis ``maxTxExUnits`` is
#: 10,000,000,000 steps and 10,000,000 memory; the larger memory limit keeps
#: the gate conservative).
TX_BUDGET = (10_000_000_000, 14_000_000)

# The Z combinator, for strict call-by-value recursion.
_FIX = "(lam f [(lam x [f (lam v [[x x] v])]) (lam x [f (lam v [[x x] v])])])"

_STEP = "[rec [[(builtin subtractInteger) k] (con integer 1)]]"

# Compressed generators of BLS12-381 G1 and G2 (zcash serialisation).
_G1 = (
    "97f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aef"
    "fb3af00adb22c6bb"
)
_G2 = (
    "93e02b6052719f607dacd3a088274f65596bd0d09920b61ab5da61bbdc7f5049334cf11213945d57"
    "e5ac7d055d042b7e024aa2b2f08f0a91260805272dc51051c6e47ad4fa403b02b4510b647ae3d177"
    "0bac0326a805bbefd48056c8c121bdb8"
)


def _discard(expr: str) -> str:
    """Evaluate ``expr`` for its cost, then take the next loop step."""
    return "[(lam _ {step}) " + expr + "]"


#: Workload name -> loop body (``{step}`` is the recursive call).
WORKLOADS: Dict[str, str] = {
    "loop": "{step}",
    "sha2-10KiB": _discard(
        "[(builtin sha2_256) (con bytestring #" + "ab" * 10240 + ")]"
    ),
    "ed25519": _discard(
        "[[[(builtin verifyEd25519Signature) (con bytestring #" + "11" * 32 + ")] "
        "(con bytestring #" + "22" * 32 + ")] (con bytestring #" + "33" * 64 + ")]"
    ),
    "bls-miller-loop": _discard(
        "[[(builtin bls12_381_millerLoop) "
        f"[(builtin bls12_381_G1_uncompress) (con bytestring #{_G1})]] "
        f"[(builtin bls12_381_G2_uncompress) (con bytestring #{_G2})]]"
    ),
}


def program_text(workload: str, n: int) -> str:
    """``(\\ctx -> go n) (I 0)``, ``go k = if k <= 0 then () else <body> (go (k - 1))``."""
    body = WORKLOADS[workload].format(step=_STEP)
    script = (
        "(lam ctx [[" + _FIX + " (lam rec (lam k "
        "(force [[[(force (builtin ifThenElse)) "
        "[[(builtin lessThanEqualsInteger) k] (con integer 0)]] "
        "(delay (con unit ()))] "
        "(delay " + body + ")])))] "
        f"(con integer {n})])"
    )
    return f"(program 1.1.0 [{script} (con data (I 0))])"


def program(workload: str, n: int) -> Program:
    return parse(program_text(workload, n))
