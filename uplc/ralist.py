"""The CEK machine's environment: a skew-binary random-access list.

Haskell: ``Data.RandomAccessList.SkewBinary`` (plutus-core 1.71.0.0,
plutus-core/index-envs/src/Data/RandomAccessList/SkewBinary.hs), the
``CekValEnv`` of ``UntypedPlutusCore.Evaluation.Machine.Cek.Internal``
(Cek/Internal.hs:322). ``cons`` is O(1) and indexing O(log n), and the
structure is persistent, so every closure can share its environment.

Representation:

* the list is ``None`` (``Nil``) or a tuple ``(size, tree, rest)`` (``BHead``),
  with the trees in non-decreasing size order;
* a tree is a tuple ``(x, left, right)``; a ``Leaf x`` is ``(x, None, None)``.

Nothing here recurses, so indices and environments of any size work.
"""

from __future__ import annotations

__all__ = ["EMPTY", "MISSING", "cons", "index_one", "length", "to_list"]

#: ``Nil``.
EMPTY = None


class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"


#: Returned by :func:`index_one` for an index the list does not hold.
MISSING = _Missing()


def cons(x, ral):
    """``cons``: two leading trees of equal size merge under a new node."""
    if ral is not None:
        rest = ral[2]
        if rest is not None and ral[0] == rest[0]:
            return ((ral[0] << 1) | 1, (x, ral[1], rest[1]), rest[2])
    return (1, (x, None, None), ral)


def index_one(ral, n: int):
    """``contIndexOne``: the element at 1-based index ``n``, or :data:`MISSING`.

    Index 0 is never bound (de Bruijn indices start at 1).
    """
    if n <= 0:
        return MISSING
    i = n - 1
    while ral is not None:
        w, t, ral = ral
        if i < w:
            # indexTree
            while True:
                if i == 0:
                    return t[0]
                if t[1] is None:
                    return MISSING
                w >>= 1
                if i <= w:
                    i -= 1
                    t = t[1]
                else:
                    i -= 1 + w
                    t = t[2]
        i -= w
    return MISSING


def length(ral) -> int:
    n = 0
    while ral is not None:
        n += ral[0]
        ral = ral[2]
    return n


def to_list(ral) -> list:
    """All elements, index 1 first (for tests and debugging)."""
    return [index_one(ral, i) for i in range(1, length(ral) + 1)]
