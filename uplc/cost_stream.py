"""Cost streams: ``CostStream`` and ``ExBudgetStream`` of plutus-core 1.71.0.0.

Haskell: ``PlutusCore.Evaluation.Machine.CostStream`` and
``PlutusCore.Evaluation.Machine.ExBudgetStream``. A costing function does not
return one number: it returns a non-empty stream of ``CostingInteger``s whose
meaning is their (saturating) sum, and the CEK machine spends the elements one
by one, checking the remaining budget after each
(``evalBuiltinApp``/``spendBudgets``, UntypedPlutusCore/Evaluation/Machine/Cek/Internal.hs:1052-1074).

A stream is a non-empty Python ``list`` of ``int``s; a one-element list is
``CostLast``. The functions below reproduce the Haskell element order and the
point where each saturating operation happens, so a stream built here has the
same elements as the Haskell one, not only the same sum.
"""

from __future__ import annotations

from typing import List, Tuple

from .sat_int import from_integer

__all__ = [
    "CostStream",
    "sum_cost_stream",
    "map_cost_stream",
    "add_cost_stream",
    "min_cost_stream",
    "zip_cost_stream",
]

#: ``CostStream``: a non-empty list; ``[c]`` is ``CostLast c``.
CostStream = List[int]


def sum_cost_stream(costs: CostStream) -> int:
    """``sumCostStream`` (CostStream.hs:71-79): a saturating left fold."""
    acc = costs[0]
    for c in costs[1:]:
        acc = from_integer(acc + c)
    return acc


def map_cost_stream(f, costs: CostStream) -> CostStream:
    """``mapCostStream`` (CostStream.hs:83-92)."""
    return [f(c) for c in costs]


def add_cost_stream(left: CostStream, right: CostStream) -> CostStream:
    """``addCostStream`` (CostStream.hs:94-105).

    Two single-element streams add to one element (``CostLast $ costL + costR``);
    otherwise the elements are interleaved, starting with the left stream and
    swapping sides after every element (``addCostStreamGo``).
    """
    if len(left) == 1 and len(right) == 1:
        return [from_integer(left[0] + right[0])]
    out: CostStream = []
    a, ia = left, 0
    b, ib = right, 0
    # addCostStreamGo (CostLast l) r = CostCons l r
    # addCostStreamGo (CostCons l ls) r = CostCons l (addCostStreamGo r ls)
    while True:
        out.append(a[ia])
        ia += 1
        if ia == len(a):
            out.extend(b[ib:])
            return out
        a, ia, b, ib = b, ib, a, ia


def min_cost_stream(left: CostStream, right: CostStream) -> CostStream:
    """``minCostStream`` (CostStream.hs:110-131).

    Takes the smaller head, pushes the difference back onto the other stream,
    and stops as soon as either stream is exhausted. For non-negative elements
    the sum of the result is the minimum of the two sums.
    """
    if len(left) == 1 and len(right) == 1:
        return [min(left[0], right[0])]
    out: CostStream = []
    # Each side is (pending head or None, iterator position) over its stream.
    l_head, l_i = left[0], 1
    r_head, r_i = right[0], 1
    while True:
        l_rest = l_i < len(left)
        r_rest = r_i < len(right)
        if l_head < r_head:
            out.append(l_head)
            # mayCostsL'' = mayCostsL'; mayCostsR'' = Just (reconsCost (costR - costL) mayCostsR')
            if not l_rest:
                return out
            r_head = from_integer(r_head - l_head)
            l_head, l_i = left[l_i], l_i + 1
        elif l_head == r_head:
            out.append(l_head)
            if not l_rest or not r_rest:
                return out
            l_head, l_i = left[l_i], l_i + 1
            r_head, r_i = right[r_i], r_i + 1
        else:
            out.append(r_head)
            if not r_rest:
                return out
            l_head = from_integer(l_head - r_head)
            r_head, r_i = right[r_i], r_i + 1


def zip_cost_stream(cpus: CostStream, mems: CostStream) -> List[Tuple[int, int]]:
    """``zipCostStream`` (ExBudgetStream.hs:58-76): pair CPU and memory elements.

    The shorter stream is padded with zeros at its end.
    """
    n = max(len(cpus), len(mems))
    return [
        (cpus[i] if i < len(cpus) else 0, mems[i] if i < len(mems) else 0)
        for i in range(n)
    ]
