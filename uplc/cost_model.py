"""Cost models and costing functions of plutus-core 1.71.0.0.

Haskell: ``PlutusCore.Evaluation.Machine.CostingFun.Core`` (the costing
function forms), ``PlutusCore.Evaluation.Machine.CostingFun.JSON`` (their JSON
names), ``PlutusCore.Evaluation.Machine.CostModelInterface`` (applying
cost-model parameters), ``PlutusCore.Evaluation.Machine.ExBudgetingDefaults``
(the default cost models per semantics variant) and
``UntypedPlutusCore.Evaluation.Machine.Cek.CekMachineCosts``.

A costing function maps the argument sizes of a builtin to a cost
**stream** (:mod:`uplc.cost_stream`), not to one number: each argument size is
itself a stream (:mod:`uplc.ex_memory_usage`), and every arithmetic step is a
saturating ``SatInt`` operation (:mod:`uplc.sat_int`) done in the order
``CostingFun/Core.hs`` does it. :meth:`CostingFun.stream` is the faithful
form; :meth:`CostingFun.cost` sums the stream for single-element sizes.
"""

import copy
import dataclasses
import datetime
import enum
import functools
import json
from pathlib import Path
from typing import Callable, Dict, Any, Union, List, Optional, Tuple
from enum import Enum


from .ast import BuiltInFun, AST
from .cost_stream import (
    CostStream,
    add_cost_stream,
    min_cost_stream,
    sum_cost_stream,
)
from .sat_int import divided_by, from_integer

#: A lazily computed argument size: ``memoryUsage`` is only forced by costing
#: functions that look at it (Note [ExMemoryUsage instances for non-constants],
#: ExMemoryUsage.hs), so a constant-cost builtin never measures its arguments.
SizeThunk = Callable[[], CostStream]


def _p(x: int, y: int) -> int:
    """``x + y`` on ``CostingInteger`` (``plusSI``)."""
    return from_integer(x + y)


def _m(x: int, y: int) -> int:
    """``x * y`` on ``CostingInteger`` (``timesSI``)."""
    return from_integer(x * y)


def _size(s: int) -> SizeThunk:
    """A single-element size stream (``CostLast s``)."""
    return lambda: [s]


def scale_linearly(intercept: int, slope: int, costs: CostStream) -> CostStream:
    """``scaleLinearly`` (CostingFun/Core.hs:316-321).

    Each element is multiplied by the slope, then the intercept is added as a
    stream of its own (``addCostStream (CostLast intercept)``).
    """
    return add_cost_stream([intercept], [_m(slope, c) for c in costs])


def scale_quadratically(c0: int, c1: int, c2: int, costs: CostStream) -> CostStream:
    """``scaleQuadratically`` (CostingFun/Core.hs:323-349) for ``c0 + c1*x + c2*x^2``.

    The polynomial is evaluated lazily over the stream: with ``r`` the running
    total of the elements seen so far, element ``x`` contributes
    ``2*a*x*r + a*x*x + b*x`` (``a = c2``, ``b = c1``), and ``c0`` is added as
    a stream of its own.
    """
    a, b = c2, c1
    out: CostStream = []
    r = 0
    for x in costs:
        # f x = 2 * a * x * r + a * x * x + b * x
        out.append(_p(_p(_m(_m(_m(2, a), x), r), _m(_m(a, x), x)), _m(b, x)))
        r = _p(r, x)
    return add_cost_stream([c0], out)


def scale_linearly_two_variables(
    intercept: int, slope1: int, costs1: CostStream, slope2: int, costs2: CostStream
) -> CostStream:
    """``scaleLinearlyTwoVariables`` (CostingFun/Core.hs:613-626)."""
    return add_cost_stream(
        [intercept],
        add_cost_stream(
            [_m(slope1, c) for c in costs1], [_m(slope2, c) for c in costs2]
        ),
    )


def evaluate_two_variable_quadratic_function(
    minimum: int,
    c00: int,
    c10: int,
    c01: int,
    c20: int,
    c11: int,
    c02: int,
    x: int,
    y: int,
) -> int:
    """``evaluateTwoVariableQuadraticFunction`` (CostingFun/Core.hs:424-441).

    ``max minVal (c00 + c10*x + c01*y + c20*x*x + c11*x*y + c02*y*y)``, with
    ``+`` and ``*`` left-associative and saturating at every step.
    """
    poly = _p(
        _p(
            _p(_p(_p(c00, _m(c10, x)), _m(c01, y)), _m(_m(c20, x), x)),
            _m(_m(c11, x), y),
        ),
        _m(_m(c02, y), y),
    )
    return max(minimum, poly)


class BudgetMode(Enum):
    CPU = "cpu"
    Memory = "memory"


@dataclasses.dataclass
class Budget:
    cpu: int
    memory: int

    def __add__(self, other: "Budget") -> "Budget":
        return Budget(self.cpu + other.cpu, self.memory + other.memory)

    def __sub__(self, other: "Budget") -> "Budget":
        return Budget(self.cpu - other.cpu, self.memory - other.memory)

    def __mul__(self, other: int) -> "Budget":
        return Budget(self.cpu * other, self.memory * other)

    def __isub__(self, other: "Budget") -> "Budget":
        self.cpu -= other.cpu
        self.memory -= other.memory
        return self

    def __iadd__(self, other: "Budget") -> "Budget":
        self.cpu += other.cpu
        self.memory += other.memory
        return self

    def __imul__(self, other: int) -> "Budget":
        self.cpu *= other
        self.memory *= other
        return self

    def __radd__(self, other: "Budget") -> "Budget":
        return Budget(self.cpu + other.cpu, self.memory + other.memory)

    def __rsub__(self, other: "Budget") -> "Budget":
        return Budget(self.cpu - other.cpu, self.memory - other.memory)

    def __rmul__(self, other: int) -> "Budget":
        return Budget(self.cpu * other, self.memory * other)

    def __ge__(self, other: "Budget") -> bool:
        return self.cpu >= other.cpu and self.memory >= other.memory

    def __gt__(self, other: "Budget") -> bool:
        return self.cpu > other.cpu and self.memory > other.memory

    def __lt__(self, other: "Budget") -> bool:
        return self.cpu < other.cpu and self.memory < other.memory

    def __le__(self, other: "Budget") -> bool:
        return self.cpu <= other.cpu and self.memory <= other.memory

    def __eq__(self, other: "Budget") -> bool:
        return self.cpu == other.cpu and self.memory == other.memory

    def exhausted(self):
        return self.cpu < 0 or self.memory < 0


def _get(network_config: Dict[str, int], key: str, current: int) -> int:
    """A parameter from ``network_config``, or the model's own value if absent.

    ``applyParams`` (CostModelInterface.hs:288-317) merges the given parameters
    over the model's flattened JSON with ``Map.preserveMissing``: a parameter
    that is not given keeps the value the model already has.
    """
    return network_config.get(key, current)


class CostingFun:
    """A costing function: one ``Model<N>Arguments`` constructor of CostingFun/Core.hs."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        """The cost stream for the given (lazy) argument size streams."""
        raise NotImplementedError("Abstract cost not implemented")

    def cost(self, *sizes: int) -> int:
        """The total cost for single-element argument sizes (``sumCostStream``)."""
        return sum_cost_stream(self.stream(*(_size(s) for s in sizes)))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        """Parses the arguments of the Plutus Core cost model description"""
        if isinstance(arguments, int):
            return ConstantCost.from_arguments(arguments)
        if "intercept" in arguments and "slope" in arguments and len(arguments) == 2:
            return LinearCost(arguments["intercept"], arguments["slope"])
        raise NotImplementedError("Cost model unknown")

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        """Updates the cost model from the network configuration"""
        raise NotImplementedError("Base model can not update")


@dataclasses.dataclass
class ConstantCost(CostingFun):
    """``Model<N>ArgumentsConstantCost``: ``CostLast c``."""

    constant: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return [self.constant]

    @classmethod
    def from_arguments(cls, arguments: int):
        return cls(arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.constant = _get(network_config, f"{prefix}-arguments", self.constant)


@dataclasses.dataclass
class LinearCost(CostingFun):
    """``OneVariableLinearFunction`` applied to the first size: ``scaleLinearly``."""

    intercept: int = 0
    slope: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return scale_linearly(self.intercept, self.slope, sizes[0]())

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept = _get(
            network_config, f"{prefix}-arguments-intercept", self.intercept
        )
        self.slope = _get(network_config, f"{prefix}-arguments-slope", self.slope)


@dataclasses.dataclass
class Derived(CostingFun):
    """A one-variable linear model applied to some function of the sizes."""

    model: CostingFun

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        return cls(CostingFun.from_arguments(arguments))

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model.update_from_network_config(network_config, prefix)


@dataclasses.dataclass
class LinearInX(Derived):
    """``Model<N>ArgumentsLinearInX``: ``scaleLinearly`` over the first size stream."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return self.model.stream(sizes[0])


@dataclasses.dataclass
class LinearInY(Derived):
    """``Model<N>ArgumentsLinearInY``: over the second size stream."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return self.model.stream(sizes[1])


@dataclasses.dataclass
class LinearInZ(Derived):
    """``ModelThreeArgumentsLinearInZ``: over the third size stream."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return self.model.stream(sizes[2])


@dataclasses.dataclass
class LinearInU(Derived):
    """``ModelFourArgumentsLinearInU``: over the fourth size stream (CostingFun/Core.hs:864-867)."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return self.model.stream(sizes[3])


@dataclasses.dataclass
class LinearInMaxYz(Derived):
    """``ModelThreeArgumentsLinearInMaxYZ`` (CostingFun/Core.hs:799-805): ``max size2 size3``."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        y = sum_cost_stream(sizes[1]())
        z = sum_cost_stream(sizes[2]())
        return self.model.stream(_size(max(y, z)))


@dataclasses.dataclass
class AddedSizes(Derived):
    """``ModelTwoArgumentsAddedSizes`` (CostingFun/Core.hs:634-638): over ``addCostStream costs1 costs2``."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return self.model.stream(lambda: add_cost_stream(sizes[0](), sizes[1]()))


@dataclasses.dataclass
class SubtractedSizes(Derived):
    """``ModelTwoArgumentsSubtractedSizes`` (CostingFun/Core.hs:638-644): ``max minSize (size1 - size2)``."""

    minimum: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        return self.model.stream(_size(max(self.minimum, from_integer(x - y))))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        # ModelSubtractedSizes has three fields; the JSON decoder requires all.
        arguments = dict(arguments)
        minimum = arguments.pop("minimum")
        return cls(CostingFun.from_arguments(arguments), minimum)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model.update_from_network_config(network_config, prefix)
        self.minimum = _get(network_config, f"{prefix}-arguments-minimum", self.minimum)


@dataclasses.dataclass
class MultipliedSizes(Derived):
    """``ModelTwoArgumentsMultipliedSizes`` (CostingFun/Core.hs:644-650): ``size1 * size2``."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        return self.model.stream(_size(_m(x, y)))


@dataclasses.dataclass
class MinSize(Derived):
    """``ModelTwoArgumentsMinSize`` (CostingFun/Core.hs:650-654): over ``minCostStream costs1 costs2``."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return self.model.stream(lambda: min_cost_stream(sizes[0](), sizes[1]()))


@dataclasses.dataclass
class MaxSize(Derived):
    """``ModelTwoArgumentsMaxSize`` (CostingFun/Core.hs:654-660): ``max size1 size2``."""

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        return self.model.stream(_size(max(x, y)))


@dataclasses.dataclass
class LinearOnDiagonal(CostingFun):
    """``ModelTwoArgumentsLinearOnDiagonal`` (``ModelConstantOrLinear``, CostingFun/Core.hs:676-686).

    On the diagonal (``size1 == size2``) ``scaleLinearly`` of ``size1``,
    otherwise the constant.
    """

    model_on_diagonal: LinearCost
    model_off_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        if x == y:
            return self.model_on_diagonal.stream(_size(x))
        return [self.model_off_diagonal.constant]

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        const_model = ConstantCost(arguments["constant"])
        linear_model = LinearCost(arguments["intercept"], arguments["slope"])
        return cls(linear_model, const_model)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_off_diagonal.constant = _get(
            network_config,
            f"{prefix}-arguments-constant",
            self.model_off_diagonal.constant,
        )
        self.model_on_diagonal.update_from_network_config(network_config, prefix)


def _nested_model_prefix(
    model: CostingFun, network_config: Dict[str, int], prefix: str
) -> str:
    """The parameter-name prefix of the inner model of a ``ModelConstantOr*`` costing function.

    Haskell flattens the JSON cost model with ``flattenObject "-"``
    (``PlutusCore.Evaluation.Machine.CostModelInterface``, plutus-core 1.71.0.0
    CostModelInterface.hs:235), so the inner model's parameters are named
    ``<prefix>-arguments-model-arguments-<field>``, e.g.
    ``divideInteger-cpu-arguments-model-arguments-c00`` (V3/ParamName.hs:68).
    Older network configuration files shipped with uplc name the quadratic inner
    model of ``divideInteger`` and friends without the ``-arguments-model``
    infix (``divideInteger-cpu-arguments-c00``); those still load. The legacy
    names are used only when the configuration has one and no Haskell-named
    inner parameter: otherwise (including an empty configuration, as
    :func:`extract_cost_model_params` passes) the Haskell names are read.
    """
    haskell_prefix = f"{prefix}-arguments-model"
    if any(k.startswith(haskell_prefix + "-") for k in network_config):
        return haskell_prefix
    if isinstance(model, QuadraticInXAndY) and any(
        k.startswith(prefix + "-arguments-c") for k in network_config
    ):
        return prefix
    return haskell_prefix


@dataclasses.dataclass
class ConstAboveDiagonal(CostingFun):
    """``ModelTwoArgumentsConstAboveDiagonal`` (CostingFun/Core.hs:706-715).

    Above the diagonal (``size1 < size2``) the constant, otherwise the inner
    two-argument model on ``CostLast size1`` and ``CostLast size2``.
    """

    model_below_equal_diagonal: CostingFun
    model_above_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        if x < y:
            return [self.model_above_diagonal.constant]
        return self.model_below_equal_diagonal.stream(_size(x), _size(y))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        model = parse_costing_fun(arguments["model"])
        const = ConstantCost(arguments["constant"])
        return cls(model, const)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_above_diagonal.constant = _get(
            network_config,
            f"{prefix}-arguments-constant",
            self.model_above_diagonal.constant,
        )
        self.model_below_equal_diagonal.update_from_network_config(
            network_config,
            _nested_model_prefix(
                self.model_below_equal_diagonal, network_config, prefix
            ),
        )


@dataclasses.dataclass
class ConstBelowDiagonal(CostingFun):
    """``ModelTwoArgumentsConstBelowDiagonal`` (CostingFun/Core.hs:696-705).

    Below the diagonal (``size1 > size2``) the constant, otherwise the inner
    two-argument model on ``CostLast size1`` and ``CostLast size2``.
    """

    model_above_equal_diagonal: CostingFun
    model_below_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        if x > y:
            return [self.model_below_diagonal.constant]
        return self.model_above_equal_diagonal.stream(_size(x), _size(y))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        model = parse_costing_fun(arguments["model"])
        const = ConstantCost(arguments["constant"])
        return cls(model, const)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_below_diagonal.constant = _get(
            network_config,
            f"{prefix}-arguments-constant",
            self.model_below_diagonal.constant,
        )
        self.model_above_equal_diagonal.update_from_network_config(
            network_config,
            _nested_model_prefix(
                self.model_above_equal_diagonal, network_config, prefix
            ),
        )


@dataclasses.dataclass
class AboveAndBelowDiagonal(CostingFun):
    """``ModelTwoArgumentsAboveAndBelowDiagonal`` (CostingFun/Core.hs:716-722).

    The inner model applied to ``(max size1 size2, min size1 size2)``; the
    constant is carried (it is a cost-model parameter) but unused. Used by
    ``divideInteger`` and ``modInteger`` from cost model D on.
    """

    model: CostingFun
    constant: ConstantCost = dataclasses.field(default_factory=lambda: ConstantCost(0))

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        return self.model.stream(_size(max(x, y)), _size(min(x, y)))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        return cls(
            parse_costing_fun(arguments["model"]), ConstantCost(arguments["constant"])
        )

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.constant.constant = _get(
            network_config, f"{prefix}-arguments-constant", self.constant.constant
        )
        self.model.update_from_network_config(
            network_config, _nested_model_prefix(self.model, network_config, prefix)
        )


@dataclasses.dataclass
class ConstOffDiagonal(CostingFun):
    """``ModelTwoArgumentsConstOffDiagonal`` (CostingFun/Core.hs:686-695).

    Off the diagonal the constant; on it, the one-argument inner model of
    ``CostLast size1``.
    """

    model_on_diagonal: CostingFun
    model_off_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        if x != y:
            return [self.model_off_diagonal.constant]
        return self.model_on_diagonal.stream(_size(x))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        return cls(
            parse_costing_fun(arguments["model"]), ConstantCost(arguments["constant"])
        )

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_off_diagonal.constant = _get(
            network_config,
            f"{prefix}-arguments-constant",
            self.model_off_diagonal.constant,
        )
        self.model_on_diagonal.update_from_network_config(
            network_config,
            _nested_model_prefix(self.model_on_diagonal, network_config, prefix),
        )


@dataclasses.dataclass
class _Quadratic(CostingFun):
    """A ``OneVariableQuadraticFunction`` ``c0 + c1*x + c2*x^2`` over one size stream."""

    c0: int = 0
    c1: int = 0
    c2: int = 0

    #: Which argument the polynomial is in.
    _ARG = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return scale_quadratically(self.c0, self.c1, self.c2, sizes[self._ARG]())

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.c0 = _get(network_config, f"{prefix}-arguments-c0", self.c0)
        self.c1 = _get(network_config, f"{prefix}-arguments-c1", self.c1)
        self.c2 = _get(network_config, f"{prefix}-arguments-c2", self.c2)


@dataclasses.dataclass
class QuadraticInX(_Quadratic):
    """``ModelOneArgumentQuadraticInX`` (CostingFun/Core.hs:357-358)."""

    _ARG = 0


@dataclasses.dataclass
class QuadraticInY(_Quadratic):
    """``ModelTwoArgumentsQuadraticInY`` (CostingFun/Core.hs:723-725)."""

    _ARG = 1


@dataclasses.dataclass
class QuadraticInZ(_Quadratic):
    """``ModelThreeArgumentsQuadraticInZ`` (CostingFun/Core.hs:780-782)."""

    _ARG = 2


@dataclasses.dataclass
class _TwoVariableQuadratic(CostingFun):
    """A ``TwoVariableQuadraticFunction`` on the summed sizes of two arguments."""

    c00: int = 0
    c01: int = 0
    c02: int = 0
    c10: int = 0
    c11: int = 0
    c20: int = 0
    minimum: int = 0

    #: Which two arguments the function is in.
    _ARGS = (0, 1)

    def stream(self, *sizes: SizeThunk) -> CostStream:
        i, j = self._ARGS
        x = sum_cost_stream(sizes[i]())
        y = sum_cost_stream(sizes[j]())
        return [
            evaluate_two_variable_quadratic_function(
                self.minimum,
                self.c00,
                self.c10,
                self.c01,
                self.c20,
                self.c11,
                self.c02,
                x,
                y,
            )
        ]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        for name in ("c00", "c10", "c01", "c20", "c11", "c02", "minimum"):
            setattr(
                self,
                name,
                _get(network_config, f"{prefix}-arguments-{name}", getattr(self, name)),
            )


@dataclasses.dataclass
class QuadraticInXAndY(_TwoVariableQuadratic):
    """``ModelTwoArgumentsQuadraticInXAndY`` (CostingFun/Core.hs:726-731)."""

    _ARGS = (0, 1)


@dataclasses.dataclass
class QuadraticInYAndZ(_TwoVariableQuadratic):
    """``ModelThreeArgumentsQuadraticInYAndZ`` (CostingFun/Core.hs:809-814)."""

    _ARGS = (1, 2)


@dataclasses.dataclass
class LiteralInYOrLinearInZ(CostingFun):
    """``ModelThreeArgumentsLiteralInYOrLinearInZ`` (CostingFun/Core.hs:783-798).

    ``integerToByteString``: if the second size (the requested width, measured
    as ``NumBytesCostedAsNumWords``) is 0, ``scaleLinearly`` over the third size
    stream; otherwise the second size stream itself.
    """

    intercept: int = 0
    slope: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        costs2 = sizes[1]()
        if sum_cost_stream(costs2) == 0:
            return scale_linearly(self.intercept, self.slope, sizes[2]())
        return costs2

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept = _get(
            network_config, f"{prefix}-arguments-intercept", self.intercept
        )
        self.slope = _get(network_config, f"{prefix}-arguments-slope", self.slope)


@dataclasses.dataclass
class _TwoVariableLinear(CostingFun):
    """A ``TwoVariableLinearFunction``: ``scaleLinearlyTwoVariables`` over two size streams."""

    intercept: int = 0
    slope1: int = 0
    slope2: int = 0

    _ARGS = (0, 1)

    def stream(self, *sizes: SizeThunk) -> CostStream:
        i, j = self._ARGS
        return scale_linearly_two_variables(
            self.intercept, self.slope1, sizes[i](), self.slope2, sizes[j]()
        )

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        for name in ("intercept", "slope1", "slope2"):
            setattr(
                self,
                name,
                _get(network_config, f"{prefix}-arguments-{name}", getattr(self, name)),
            )


@dataclasses.dataclass
class LinearInXAndY(_TwoVariableLinear):
    """``ModelTwoArgumentsLinearInXAndY`` (CostingFun/Core.hs:672-675)."""

    _ARGS = (0, 1)


@dataclasses.dataclass
class LinearInYAndZ(_TwoVariableLinear):
    """``ModelThreeArgumentsLinearInYAndZ`` (CostingFun/Core.hs:805-808)."""

    _ARGS = (1, 2)


@dataclasses.dataclass
class LinearInY2(CostingFun):
    """``ModelTwoArgumentsLinearInY2`` (CostingFun/Core.hs:668-671): ``scaleLinearly`` over the second size.

    Its parameters are a ``ModelSubtractedSizes`` record, so it also carries a
    ``minimum``, which the cost ignores.
    """

    intercept: int = 0
    slope: int = 0
    minimum: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        return scale_linearly(self.intercept, self.slope, sizes[1]())

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        for name in ("intercept", "slope", "minimum"):
            setattr(
                self,
                name,
                _get(network_config, f"{prefix}-arguments-{name}", getattr(self, name)),
            )


@dataclasses.dataclass
class WithInteractionInXAndY(CostingFun):
    """``ModelTwoArgumentsWithInteractionInXAndY`` (CostingFun/Core.hs:732-736).

    ``evaluateTwoVariableWithInteractionFunction`` (CostingFun/Core.hs:536-552):
    ``c10*x + c01*y + c11*(x*y) + c00``, saturating at every step.
    """

    c00: int = 0
    c10: int = 0
    c01: int = 0
    c11: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        x = sum_cost_stream(sizes[0]())
        y = sum_cost_stream(sizes[1]())
        return [
            _p(
                _p(_p(_m(self.c10, x), _m(self.c01, y)), _m(self.c11, _m(x, y))),
                self.c00,
            )
        ]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        for name in ("c00", "c10", "c01", "c11"):
            setattr(
                self,
                name,
                _get(network_config, f"{prefix}-arguments-{name}", getattr(self, name)),
            )


@dataclasses.dataclass
class ExpModCost(CostingFun):
    """``ModelThreeArgumentsExpModCost`` for ``expModInteger a e m`` (CostingFun/Core.hs:815-820).

    ``evaluateExpModCostingFunction`` (CostingFun/Core.hs:460-480):
    ``cost0 = c00 + c11*e*m + c12*e*m*m`` over the sizes of ``e`` and ``m``,
    plus ``cost0 `dividedBy` 2`` when ``a`` is larger than ``m``.
    """

    coefficient00: int = 0
    coefficient11: int = 0
    coefficient12: int = 0

    def stream(self, *sizes: SizeThunk) -> CostStream:
        aa = sum_cost_stream(sizes[0]())
        ee = sum_cost_stream(sizes[1]())
        mm = sum_cost_stream(sizes[2]())
        cost0 = _p(
            _p(self.coefficient00, _m(_m(self.coefficient11, ee), mm)),
            _m(_m(_m(self.coefficient12, ee), mm), mm),
        )
        if aa <= mm:
            return [cost0]
        return [_p(cost0, divided_by(cost0, 2))]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        for name in ("coefficient00", "coefficient11", "coefficient12"):
            setattr(
                self,
                name,
                _get(network_config, f"{prefix}-arguments-{name}", getattr(self, name)),
            )


# we automatically parse the model of each builtin from
# https://github.com/input-output-hk/plutus/blob/43ecfc3403cf908c55af57c8461e96e8b131b97c/plutus-core/cost-model/data/builtinCostModel.json


@dataclasses.dataclass
class BuiltinCostModel:
    cpu: Dict[BuiltInFun, CostingFun]
    memory: Dict[BuiltInFun, CostingFun]


class CekOp(enum.Enum):
    Const = enum.auto()
    Var = enum.auto()
    Lam = enum.auto()
    Apply = enum.auto()
    Delay = enum.auto()
    Force = enum.auto()
    Builtin = enum.auto()
    Startup = enum.auto()
    Constr = enum.auto()
    Case = enum.auto()


@dataclasses.dataclass
class CekMachineCostModel:
    cpu: Dict[CekOp, ConstantCost]
    memory: Dict[CekOp, ConstantCost]


COSTING_FUN_DICT = {
    fun.__name__: fun
    for fun in (
        ConstBelowDiagonal,
        ConstantCost,
        ConstAboveDiagonal,
        LinearOnDiagonal,
        LinearCost,
        AddedSizes,
        MultipliedSizes,
        MinSize,
        MaxSize,
        LinearInX,
        LinearInY,
        LinearInZ,
        LinearInMaxYz,
        LinearInYAndZ,
        SubtractedSizes,
        QuadraticInY,
        QuadraticInZ,
        QuadraticInXAndY,
        LiteralInYOrLinearInZ,
        AboveAndBelowDiagonal,
        ConstOffDiagonal,
        ExpModCost,
        LinearInU,
        LinearInXAndY,
        LinearInY2,
        QuadraticInX,
        QuadraticInYAndZ,
        WithInteractionInXAndY,
    )
}


def parse_costing_fun(model: dict):
    type, arguments = model["type"], model["arguments"]
    CamelCaseType = "".join(x.capitalize() for x in type.split("_"))
    costing_fun = COSTING_FUN_DICT[CamelCaseType]
    return costing_fun.from_arguments(arguments)


def parse_builtin_cost_model(model: dict):
    cost_model = BuiltinCostModel({}, {})
    for fun, d in model.items():
        builtin_fun_name = "_".join(x[:1].capitalize() + x[1:] for x in fun.split("_"))
        builtin_fun = BuiltInFun.__dict__[builtin_fun_name]
        cost_model.memory[builtin_fun] = parse_costing_fun(d["memory"])
        cost_model.cpu[builtin_fun] = parse_costing_fun(d["cpu"])
    return cost_model


def cost_model_builtin_name(builtin: BuiltInFun) -> str:
    """The name of a builtin in cost models and parameter names: ``bls12_381_G1_add``.

    It is the Haskell ``DefaultFun`` constructor with its first letter lowered
    (the ``ToJSON`` keys of ``BuiltinCostModelBase`` and ``showParamName``).
    The Python enum name cannot be used: ``Bls12_381_G1_Add`` differs from
    ``Bls12_381_G1_add`` past the first letter.
    """
    from .ledger_api.versions import haskell_builtin_name

    name = haskell_builtin_name(builtin)
    return name[:1].lower() + name[1:]


def updated_builtin_cost_model_from_network_config(
    builtin_cost_model: BuiltinCostModel, network_config: Dict[str, int]
):
    builtin_cost_model = copy.deepcopy(builtin_cost_model)
    for mode, cost_fun_dicts in (
        ("cpu", builtin_cost_model.cpu),
        ("memory", builtin_cost_model.memory),
    ):
        for builtin, cost_model in cost_fun_dicts.items():
            prefix = f"{cost_model_builtin_name(builtin)}-{mode}"
            if not any(k.startswith(prefix + "-") for k in network_config):
                # The network configuration files shipped with uplc spell the
                # BLS builtins from the Python enum: bls12_381_G1_Add.
                legacy = f"{builtin.name[:1].lower()}{builtin.name[1:]}-{mode}"
                if any(k.startswith(legacy + "-") for k in network_config):
                    prefix = legacy
            cost_model.update_from_network_config(network_config, prefix)
    return builtin_cost_model


class PlutusVersion(enum.Enum):
    PlutusV1 = "PlutusV1"
    PlutusV2 = "PlutusV2"
    PlutusV3 = "PlutusV3"


@functools.lru_cache()
def default_builtin_cost_model_base():
    # TODO choose different base cost model based on Plutus Version
    builtinCostModel = (
        Path(__file__)
        .parent.joinpath("cost_model_files")
        .joinpath("base")
        .joinpath("builtinCostModel.json")
    )
    with open(builtinCostModel) as f:
        d = json.load(f)
    return parse_builtin_cost_model(d)


NETWORK_CONFIG_DIR = Path(__file__).parent.joinpath("cost_model_files")


def load_network_config(config_date: datetime.date):
    """
    Loads the network config from the network config directory that was released last before the given date
    """
    latest_date = None
    latest_dir_name = None
    for dir in NETWORK_CONFIG_DIR.iterdir():
        if not dir.is_dir():
            continue
        try:
            dir_date = datetime.date.fromisoformat(dir.name)
        except ValueError:
            continue
        if dir_date > config_date:
            continue
        if latest_date is None or dir_date > latest_date:
            latest_date = dir_date
            latest_dir_name = dir.name
    network_config_dir = NETWORK_CONFIG_DIR.joinpath(latest_dir_name)
    file = None
    for file in network_config_dir.iterdir():
        if file.suffix == ".json":
            break
    if file is None:
        raise ValueError("Latest network config could not be loaded")
    with open(file) as f:
        d = json.load(f)
    return d


@functools.lru_cache(maxsize=1)
def latest_network_config():
    """
    Loads the latest network config from the network config directory that is most recent
    """
    return load_network_config(datetime.date.today())


def latest_network_config_plutus(plutus_version: PlutusVersion):
    return latest_network_config()[plutus_version.value]


def default_builtin_cost_model(plutus_version: PlutusVersion):
    return updated_builtin_cost_model_from_network_config(
        default_builtin_cost_model_base(), latest_network_config_plutus(plutus_version)
    )


@functools.lru_cache()
def default_builtin_cost_model_plutus_v1():
    return default_builtin_cost_model(PlutusVersion.PlutusV1)


@functools.lru_cache()
def default_builtin_cost_model_plutus_v2():
    return default_builtin_cost_model(PlutusVersion.PlutusV2)


@functools.lru_cache()
def default_builtin_cost_model_plutus_v3():
    return default_builtin_cost_model(PlutusVersion.PlutusV3)


def parse_cek_machine_cost_model(model: dict):
    cost_model = CekMachineCostModel({}, {})
    for op, d in model.items():
        enum_name = str(op)[len("cek") :][: -len("Cost")]
        cek_op = CekOp.__dict__[enum_name]
        cost_model.memory[cek_op] = ConstantCost(d["exBudgetMemory"])
        cost_model.cpu[cek_op] = ConstantCost(d["exBudgetCPU"])
    return cost_model


@functools.lru_cache()
def default_cek_machine_cost_model_base():
    builtinCostModel = (
        Path(__file__)
        .parent.joinpath("cost_model_files")
        .joinpath("base")
        .joinpath("cekMachineCosts.json")
    )
    with open(builtinCostModel) as f:
        d = json.load(f)
    return parse_cek_machine_cost_model(d)


def updated_cek_machine_cost_model_from_network_config(
    cek_machine_cost_model: CekMachineCostModel, network_config: Dict[str, int]
):
    cek_machine_cost_model = copy.deepcopy(cek_machine_cost_model)
    for mode, cost_fun_dicts in (
        ("CPU", cek_machine_cost_model.cpu),
        ("Memory", cek_machine_cost_model.memory),
    ):
        for cek_op, cost_model in cost_fun_dicts.items():
            cek_op_name = f"cek{cek_op.name}Cost"
            cost_model.constant = _get(
                network_config, f"{cek_op_name}-exBudget{mode}", cost_model.constant
            )
    return cek_machine_cost_model


def default_cek_machine_cost_model(plutus_version: PlutusVersion):
    return updated_cek_machine_cost_model_from_network_config(
        default_cek_machine_cost_model_base(),
        latest_network_config_plutus(plutus_version),
    )


@functools.lru_cache()
def default_cek_machine_cost_model_plutus_v1():
    return default_cek_machine_cost_model(PlutusVersion.PlutusV1)


@functools.lru_cache()
def default_cek_machine_cost_model_plutus_v2():
    return default_cek_machine_cost_model(PlutusVersion.PlutusV2)


@functools.lru_cache()
def default_cek_machine_cost_model_plutus_v3():
    return default_cek_machine_cost_model(PlutusVersion.PlutusV3)


def default_budget():
    return Budget(memory=14000000, cpu=10000000000)


PLUTUS_1_71_COST_MODEL_DIR = Path(__file__).parent.joinpath(
    "cost_model_files", "plutus-1.71.0.0"
)


#: The cost models plutus 1.71.0.0 ships (``plutus-core/cost-model/data``).
COST_MODEL_NAMES = ("A", "B", "C", "D", "E")


@functools.lru_cache()
def builtin_cost_model_named(name: str) -> BuiltinCostModel:
    """``builtinCostModelVariant<name>``: ``builtinCostModel<name>.json`` of plutus 1.71.0.0.

    Haskell: ``PlutusCore.Evaluation.Machine.ExBudgetingDefaults``
    (ExBudgetingDefaults.hs:62-140). ``name`` is one of :data:`COST_MODEL_NAMES`.
    """
    if name not in COST_MODEL_NAMES:
        raise ValueError(f"unknown cost model {name!r}")
    with open(PLUTUS_1_71_COST_MODEL_DIR.joinpath(f"builtinCostModel{name}.json")) as f:
        return parse_builtin_cost_model(json.load(f))


@functools.lru_cache()
def cek_machine_cost_model_named(name: str) -> CekMachineCostModel:
    """``cekMachineCostsVariant<name>``: ``cekMachineCosts<name>.json`` of plutus 1.71.0.0.

    Cost model A charges 23000 CPU per machine step, B to E 16000.
    """
    if name not in COST_MODEL_NAMES:
        raise ValueError(f"unknown cost model {name!r}")
    with open(PLUTUS_1_71_COST_MODEL_DIR.joinpath(f"cekMachineCosts{name}.json")) as f:
        return parse_cek_machine_cost_model(json.load(f))


def builtin_cost_model_for_variant(semvar) -> BuiltinCostModel:
    """The builtin cost model of a semantics variant, with its default parameters.

    ``builtinCostModelFor`` (ExBudgetingDefaults.hs:243-253): F uses D's model
    and G uses E's. To apply on-chain parameters, pass the result to
    :func:`updated_builtin_cost_model_from_network_config`.
    """
    from .semantics import cost_model_name_for_variant

    return builtin_cost_model_named(cost_model_name_for_variant(semvar))


def cek_machine_cost_model_for_variant(semvar) -> CekMachineCostModel:
    """The machine step costs of a semantics variant (``cekCostModelForVariant``)."""
    from .semantics import cost_model_name_for_variant

    return cek_machine_cost_model_named(cost_model_name_for_variant(semvar))


@functools.lru_cache()
def builtin_cost_model_variant_e() -> BuiltinCostModel:
    """``builtinCostModelVariantE``: ``builtinCostModelE.json`` of plutus 1.71.0.0, with its own parameters.

    Haskell: ``PlutusCore.Evaluation.Machine.ExBudgetingDefaults``. Cost model E
    is the one PlutusV3 uses between the van Rossem (PV 11) and Dijkstra
    hard forks (``PlutusLedgerApi.MachineParameters``, semantics variant E),
    and the one Haskell's tests use (``defaultBuiltinCostModelForTesting``,
    ExBudgetingDefaults.hs:296-297).
    """
    return builtin_cost_model_named("E")


@functools.lru_cache()
def cek_machine_cost_model_variant_e() -> CekMachineCostModel:
    """``cekMachineCostsVariantE``: ``cekMachineCostsE.json`` of plutus 1.71.0.0.

    ``defaultCekMachineCostsForTesting`` (ExBudgetingDefaults.hs:293-294).
    """
    return cek_machine_cost_model_named("E")


def default_builtin_cost_model_for_testing() -> BuiltinCostModel:
    """``defaultBuiltinCostModelForTesting``: the cost model the plutus conformance suite budgets with.

    ``PlutusConformance.Common.runUplcEvalTests`` evaluates with
    ``defaultCostModelParamsForTesting`` (= ``defaultCostModelParamsE``).
    """
    return builtin_cost_model_variant_e()


def default_cek_machine_cost_model_for_testing() -> CekMachineCostModel:
    """``defaultCekMachineCostsForTesting`` (cek machine costs of variant E)."""
    return cek_machine_cost_model_variant_e()


class CostModelApplyError(ValueError):
    """``CostModelApplyError`` (CostModelInterface.hs:244-253): applying parameters failed.

    ``str()`` is Haskell's ``Pretty`` text (``"applyParams error: ..."``,
    CostModelInterface.hs:262-272), :meth:`show` its derived ``Show``.
    The constructors are :class:`CMUnknownParamError`,
    :class:`CMInternalReadError` and :class:`CMInternalWriteError`.
    """

    @property
    def kind(self) -> str:
        return type(self).__name__

    def show(self, d: int = 0) -> str:
        return self.kind

    def __eq__(self, other) -> bool:
        return type(self) is type(other) and self.args == other.args

    def __hash__(self) -> int:
        return hash((type(self), self.args))


class CMUnknownParamError(CostModelApplyError):
    """``CMUnknownParamError !Text``: a parameter the target cost model does not have."""

    def __init__(self, name: str):
        self.name = name
        super().__init__(name)

    def show(self, d: int = 0) -> str:
        from .pretty.hshow import con, show_string

        return con("CMUnknownParamError", [show_string(self.name)], d)

    def __str__(self) -> str:
        return f"applyParams error: No such parameter in target cost model: {self.name}"


class CMInternalReadError(CostModelApplyError):
    """``CMInternalReadError``: the model did not serialise to a JSON object."""

    def __init__(self):
        super().__init__()

    def __str__(self) -> str:
        return (
            "applyParams error: Internal problem occurred upon reading the given "
            "cost model parameters"
        )


class CMInternalWriteError(CostModelApplyError):
    """``CMInternalWriteError !String``: the applied parameters did not parse back."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)

    def show(self, d: int = 0) -> str:
        from .pretty.hshow import con, show_string

        return con("CMInternalWriteError", [show_string(self.message)], d)

    def __str__(self) -> str:
        return (
            "applyParams error: Internal problem occurred upon generating the applied "
            f"cost model parameters with JSON error: {self.message}"
        )


#: ``cekMachineCostsPrefix`` (CostModelInterface.hs): the parameters of the machine model.
CEK_MACHINE_COSTS_PREFIX = "cek"


def _flatten_cost_model_json(obj, prefix: str, out: Dict[str, int]) -> None:
    """``flattenObject`` with ``-`` separators, keeping the numeric leaves.

    Haskell: ``extractCostModelParams`` (PlutusCore/Evaluation/Machine/CostModelInterface.hs:334-338).
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten_cost_model_json(v, f"{prefix}-{k}" if prefix else k, out)
    elif isinstance(obj, int) and not isinstance(obj, bool):
        out[prefix] = obj


@functools.lru_cache()
def _default_cost_model_params_named(name: str) -> Dict[str, int]:
    if name not in COST_MODEL_NAMES:
        raise ValueError(f"unknown cost model {name!r}")
    out: Dict[str, int] = {}
    for file in (f"builtinCostModel{name}.json", f"cekMachineCosts{name}.json"):
        with open(PLUTUS_1_71_COST_MODEL_DIR.joinpath(file)) as f:
            _flatten_cost_model_json(json.load(f), "", out)
    return out


class _ParamReader(dict):
    """An empty parameter mapping that records each parameter read from it.

    Every ``update_from_network_config`` reads its parameters by name through
    :func:`_get`, which falls back to the model's own value. Applying this
    mapping therefore changes nothing and records the name and current value of
    every parameter the apply path knows, which is the model re-serialised in
    the parameter names :func:`cost_models_for_variant` applies.
    """

    def __init__(self) -> None:
        super().__init__()
        self.read: Dict[str, int] = {}

    def get(self, key, default=None):
        if key in self.read:
            raise CMInternalReadError()
        self.read[key] = default
        return default


def extract_cost_model_params(
    cek_machine_cost_model: CekMachineCostModel,
    builtin_cost_model: BuiltinCostModel,
) -> Dict[str, int]:
    """The flattened parameters of parsed cost models.

    Haskell: ``extractCostModelParams`` (``flattenObject`` of ``toJSON``,
    PlutusCore/Evaluation/Machine/CostModelInterface.hs:334-338) on a
    ``CostModel`` (machine costs and builtin costs), which is what
    ``uplc dump-cost-model -S <variant>`` prints (``runDumpModel``,
    plutus-ledger-api/executables/src/PlutusCore/Executable/Common.hs:531-534).
    The names come from the same code that applies parameters, so a match with
    Haskell's dump shows both the parsed values and the names they are applied by.
    """
    reader = _ParamReader()
    updated_cek_machine_cost_model_from_network_config(cek_machine_cost_model, reader)
    updated_builtin_cost_model_from_network_config(builtin_cost_model, reader)
    return dict(reader.read)


def default_cost_model_params_for_variant(semvar) -> Dict[str, int]:
    """``defaultCostModelParamsForVariant`` (ExBudgetingDefaults.hs:178-186).

    The flattened parameters (``"addInteger-cpu-arguments-intercept"``,
    ``"cekApplyCost-exBudgetCPU"``, ...) of the variant's cost model.
    """
    from .semantics import cost_model_name_for_variant

    return dict(_default_cost_model_params_named(cost_model_name_for_variant(semvar)))


def cost_models_for_variant(
    semvar, params: Optional[Dict[str, int]] = None
) -> Tuple[CekMachineCostModel, BuiltinCostModel]:
    """The machine and builtin cost models of a variant with ``params`` applied.

    Haskell: ``applyCostModelParams`` (CostModelInterface.hs:372-382) onto
    ``cekCostModelForVariant semvar`` (``mkMachineVariantParametersFor``,
    PlutusCore/Evaluation/Machine/MachineParameters/Default.hs:66-78):
    each given parameter replaces the default of the same name; parameters that
    are not given keep the variant's default (``Map.preserveMissing``), and a
    parameter the model does not have raises :class:`CostModelApplyError`
    (``CMUnknownParamError``, ``failMissing``). ``params`` uses the flattened names
    of :func:`default_cost_model_params_for_variant`, as
    :func:`uplc.ledger_api.param_name.to_cost_model_params` produces them.
    """
    merged = default_cost_model_params_for_variant(semvar)
    if params:
        # ``applySplitCostModelParams``: the machine parameters (prefix ``cek``)
        # are applied first, then the builtin ones; ``Map.mergeA failMissing``
        # meets the keys in ascending order, so the first unknown one fails.
        machine = sorted(k for k in params if k.startswith(CEK_MACHINE_COSTS_PREFIX))
        builtin = sorted(
            k for k in params if not k.startswith(CEK_MACHINE_COSTS_PREFIX)
        )
        for part in (machine, builtin):
            for name in part:
                if name not in merged:
                    raise CMUnknownParamError(name)
        merged.update(params)
    return (
        updated_cek_machine_cost_model_from_network_config(
            cek_machine_cost_model_for_variant(semvar), merged
        ),
        updated_builtin_cost_model_from_network_config(
            builtin_cost_model_for_variant(semvar), merged
        ),
    )
