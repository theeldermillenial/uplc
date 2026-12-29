"""The workloads of vibe-node's CEK timing gate (m7.5.6), at the devnet budget.

vibe-node's ``infra/devnet/scripts/cek_timing_gate.py`` times six scripts
through the node's phase-2 path: the four of :mod:`max_budget_cases` and two
loops that call one cheap builtin per iteration (``GATE_EXTRA`` there, copied
here word for word), each at the largest iteration count whose Haskell budget
fits the devnet's ``maxTxExUnits`` (10,000,000,000 steps, 140,000,000
memory). ``tests/golden/cek_timing_gate_m7.5.6.golden.json`` is that run's
golden, as the plutus 1.71.0.0 ``uplc`` recorded it (vibe-node
``infra/devnet/results/m7.5.6/golden.json``, SHA-256
``289af343f4dc4e935af91404686c6a234a693aaa25100905149a1b1e2d4d1a0a``).

``tests/test_cek_timing_gate.py`` checks uplc's budgets against it and
``benchmarks/cek_timing_gate.py`` times uplc on it (vibe-node m7.5.12).
"""

from __future__ import annotations

from typing import Dict

import max_budget_cases as _cases
from uplc.ast import Program
from uplc.tools import parse

#: The devnet's ``maxTxExUnits`` (cpu, memory).
GATE_BUDGET = (10_000_000_000, 140_000_000)

#: ``GATE_EXTRA`` of vibe-node's cek_timing_gate.py.
GATE_EXTRA: Dict[str, str] = {
    "add-integer": _cases._discard(
        "[[(builtin addInteger) (con integer 1)] (con integer 2)]"
    ),
    "unconstr-data": _cases._discard(
        "[(builtin unConstrData) (con data (Constr 0 []))]"
    ),
}

WORKLOADS: Dict[str, str] = {**_cases.WORKLOADS, **GATE_EXTRA}

#: The three workloads the m7.5.6 run failed on (p99 over 250 ms).
FAILING = ("loop", "add-integer", "unconstr-data")


def program_text(workload: str, n: int) -> str:
    """:func:`max_budget_cases.program_text` over :data:`WORKLOADS`."""
    saved = dict(_cases.WORKLOADS)
    try:
        _cases.WORKLOADS.clear()
        _cases.WORKLOADS.update(WORKLOADS)
        return _cases.program_text(workload, n)
    finally:
        _cases.WORKLOADS.clear()
        _cases.WORKLOADS.update(saved)


def program(workload: str, n: int) -> Program:
    return parse(program_text(workload, n))
