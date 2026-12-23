"""Argument size measures: ``PlutusCore.Evaluation.Machine.ExMemoryUsage`` (plutus-core 1.71.0.0).

``memoryUsage`` gives a ``CostRose``, a lazy tree of ``CostingInteger``s, which
the costing functions see flattened to a ``CostStream``
(``flattenCostRose``, a pre-order walk: a node's own cost, then its subtrees
left to right; ExMemoryUsage.hs:133-159). :func:`memory_usage` returns that
flattened stream as a list, so a ``Data`` object or a long list contributes
one element per node or per chunk, exactly as in Haskell.

The size of a value that is not a constant (a lambda, a delay, a partially
applied builtin or an SOP ``constr`` value) is 1: ``instance ExMemoryUsage
(CekValue uni fun ann)`` (UntypedPlutusCore/Evaluation/Machine/Cek/Internal.hs:751-759).

The newtype wrappers that some denotations use to pick another measure
(Note [Alternative memory usage instances]) are the ``*_costed_*`` functions
and the ``value_*`` / :func:`data_node_count` functions below. Each one falls
back to :func:`memory_usage` for an argument of another type: such an argument
fails to unlift when the builtin runs, after its cost has been spent.
"""

from __future__ import annotations

from typing import List

from . import ast as _ast
from . import value as _value
from .sat_int import MAX_BOUND, from_integer

__all__ = [
    "memory_usage",
    "memory_usage_integer",
    "integer_costed_literally",
    "num_bytes_costed_as_num_words",
    "text_costed_by_byte_length",
    "one",
    "value_total_size",
    "value_outer_size",
    "value_outer_depth",
    "value_max_depth",
    "data_node_count",
]

#: Chunk length of the ``[a]`` and ``Text`` instances (ExMemoryUsage.hs:222-228, 327-334).
_CHUNK = 100

#: ``g1ElementCost`` / ``g2ElementCost`` / ``mlResultElementCost``:
#: ``memSizeBytes `div` 8`` with 144, 288 and 576 bytes
#: (PlutusCore/Crypto/BLS12_381/{G1,G2,Pairing}.hs; ExMemoryUsage.hs:492-516).
_G1_ELEMENT_COST = 144 // 8
_G2_ELEMENT_COST = 288 // 8
_ML_RESULT_ELEMENT_COST = 576 // 8


def memory_usage_integer(i: int) -> int:
    """``memoryUsageInteger`` (ExMemoryUsage.hs:248-254): 64-bit words, 1 for 0.

    ``integerLog2 (abs i) `div` 64 + 1``; ``integerLog2 n`` is
    ``n.bit_length() - 1`` for ``n > 0``.
    """
    if i == 0:
        return 1
    return from_integer((abs(i).bit_length() - 1) // 64 + 1)


def _byte_string_words(n: int) -> int:
    """``instance ExMemoryUsage BS.ByteString`` (ExMemoryUsage.hs:320-325).

    ``((n - 1) `quot` 8) + 1``: ``quot`` truncates towards zero, so the empty
    bytestring measures 1.
    """
    return 1 if n == 0 else (n - 1) // 8 + 1


def _chunked(n: int, *, empty_tail: bool) -> List[int]:
    """The 100-element chunks of the ``[a]`` and ``Text`` instances.

    ``[a]`` uses ``dropN @100``, which succeeds on exactly 100 remaining
    elements and then measures the empty rest as 0 (``empty_tail``); ``Text``
    tests whether anything is left after ``T.drop 100``, so it does not.
    """
    out: List[int] = []
    if empty_tail:
        while n >= _CHUNK:
            out.append(_CHUNK)
            n -= _CHUNK
    else:
        while n > _CHUNK:
            out.append(_CHUNK)
            n -= _CHUNK
    out.append(n)
    return out


def _data_stream(d) -> List[int]:
    """``instance ExMemoryUsage Data`` (``sizeData``, ExMemoryUsage.hs:383-398), flattened.

    Every node costs 4 (``addConstantRose dataNodeRose``); an ``I`` or ``B``
    leaf adds its integer or bytestring size to its own node. A ``Map``'s
    children are ``k1, v1, k2, v2, ...``. Iterative, in pre-order.
    """
    out: List[int] = []
    stack = [d]
    while stack:
        x = stack.pop()
        if isinstance(x, _ast.PlutusInteger):
            out.append(from_integer(4 + memory_usage_integer(x.value)))
        elif isinstance(x, _ast.PlutusByteString):
            out.append(from_integer(4 + _byte_string_words(len(x.value))))
        elif isinstance(x, _ast.PlutusConstr):
            out.append(4)
            stack.extend(reversed(x.fields))
        elif isinstance(x, _ast.PlutusList):
            out.append(4)
            stack.extend(reversed(x.value))
        elif isinstance(x, _ast.PlutusMap):
            out.append(4)
            children = []
            for k, v in x.value:
                children.append(k)
                children.append(v)
            stack.extend(reversed(children))
        else:
            raise TypeError(f"not a Plutus Data value: {type(x).__name__}")
    return out


def memory_usage(c) -> List[int]:
    """``flattenCostRose . memoryUsage`` of a CEK value, as a ``CostStream``."""
    if isinstance(c, _ast.PlutusData):
        return _data_stream(c)
    if isinstance(c, _ast.BuiltinInteger):
        return [memory_usage_integer(c.value)]
    if isinstance(c, _ast.BuiltinByteString):
        return [_byte_string_words(len(c.value))]
    if isinstance(c, _ast.BuiltinString):
        # instance ExMemoryUsage T.Text: characters, in chunks of 100 (ExMemoryUsage.hs:327-334).
        return _chunked(len(c.value), empty_tail=False)
    if isinstance(c, (_ast.BuiltinUnit, _ast.BuiltinBool)):
        return [1]
    if isinstance(c, _ast.BuiltinList):
        # instance ExMemoryUsage [a]: the spine, in batches of 100 (ExMemoryUsage.hs:222-228).
        return _chunked(len(c.values), empty_tail=True)
    if isinstance(c, _ast.BuiltinArray):
        # instance ExMemoryUsage (Vector a): the length (ExMemoryUsage.hs:234-236).
        return [from_integer(len(c.values))]
    if isinstance(c, _ast.BuiltinPair):
        # instance ExMemoryUsage (a, b): maxBound, "so that we'll notice if this
        # assumption is ever violated" (ExMemoryUsage.hs:200-206).
        return [MAX_BOUND]
    if isinstance(c, _ast.BuiltinValue):
        return [value_total_size_of(c)]
    if isinstance(c, _ast.BuiltinBLS12381G1Element):
        return [_G1_ELEMENT_COST]
    if isinstance(c, _ast.BuiltinBLS12381G2Element):
        return [_G2_ELEMENT_COST]
    if isinstance(c, _ast.BuiltinBLS12381Mlresult):
        return [_ML_RESULT_ELEMENT_COST]
    if isinstance(c, _ast.Constant):
        raise TypeError(f"no ExMemoryUsage for constant {type(c).__name__}")
    # VDelay, VLamAbs, VBuiltin, VConstr
    return [1]


def value_total_size_of(c) -> int:
    """``Value.totalSize``: the number of (currency, token) entries."""
    return from_integer(sum(len(tokens) for _, tokens in c.entries))


# --- Newtype-wrapper measures (singleton roses unless noted) -----------------------


def integer_costed_literally(c) -> List[int]:
    """``IntegerCostedLiterally``: ``fromIntegral (abs n)``, narrowed to ``maxBound`` (ExMemoryUsage.hs:305-309)."""
    if isinstance(c, _ast.BuiltinInteger):
        return [from_integer(abs(c.value))]
    return memory_usage(c)


def num_bytes_costed_as_num_words(c) -> List[int]:
    """``NumBytesCostedAsNumWords``: ``((abs n - 1) `div` 8) + 1`` (ExMemoryUsage.hs:288-292).

    ``div`` floors, so a width of 0 measures 0; the result is narrowed by
    ``fromIntegral``.
    """
    if isinstance(c, _ast.BuiltinInteger):
        return [from_integer((abs(c.value) - 1) // 8 + 1)]
    return memory_usage(c)


def text_costed_by_byte_length(c) -> List[int]:
    """``TextCostedByByteLength``: UTF-8 length in bytes ``quot`` 4 (ExMemoryUsage.hs:337-342)."""
    if isinstance(c, _ast.BuiltinString):
        return [len(c.value.encode("utf-8", "surrogatepass")) // 4]
    return memory_usage(c)


def one(c) -> List[int]:
    """``ExMemoryUsage`` of ``Int``, ``Word8`` and ``Word64``: 1 (ExMemoryUsage.hs:268-274, 344-346)."""
    return [1]


def value_total_size(c) -> List[int]:
    """``ValueTotalSize`` (ExMemoryUsage.hs:421-426)."""
    if isinstance(c, _ast.BuiltinValue):
        return [value_total_size_of(c)]
    return memory_usage(c)


def value_outer_size(c) -> List[int]:
    """``ValueOuterSize``: the number of currencies (ExMemoryUsage.hs:428-432)."""
    if isinstance(c, _ast.BuiltinValue):
        return [from_integer(len(c.entries))]
    return memory_usage(c)


def value_outer_depth(c) -> List[int]:
    """``ValueOuterDepth`` (ExMemoryUsage.hs:443-451)."""
    if isinstance(c, _ast.BuiltinValue):
        return [from_integer(_value.outer_depth(c.entries))]
    return memory_usage(c)


def value_max_depth(c) -> List[int]:
    """``ValueMaxDepth`` (ExMemoryUsage.hs:453-482)."""
    if isinstance(c, _ast.BuiltinValue):
        return [from_integer(_value.max_depth(c.entries))]
    return memory_usage(c)


def data_node_count(c) -> List[int]:
    """``DataNodeCount`` (ExMemoryUsage.hs:400-413): a ``CostRose 1`` per node, flattened.

    The stream has one element, 1, per ``Data`` node, in pre-order.
    """
    if isinstance(c, _ast.PlutusData):
        out: List[int] = []
        stack = [c]
        while stack:
            x = stack.pop()
            out.append(1)
            if isinstance(x, _ast.PlutusConstr):
                stack.extend(x.fields)
            elif isinstance(x, _ast.PlutusList):
                stack.extend(x.value)
            elif isinstance(x, _ast.PlutusMap):
                for k, v in x.value:
                    stack.append(k)
                    stack.append(v)
        return out
    return memory_usage(c)
