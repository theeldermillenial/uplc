import copy
import dataclasses
import datetime
import enum
import functools
import json
import math
from pathlib import Path
from typing import Dict, Any, Union, List, Optional, Tuple
from enum import Enum


from .ast import BuiltInFun, AST

# 30000000 appears to be default (see https://github.com/aiken-lang/aiken/blob/e1d46fa8f063445da8c0372e3c031c8a11ad0b14/crates/uplc/src/machine/cost_model.rs#L3376)
DEFAULT_COST_COEFF = 30000000000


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


class CostingFun:
    def cost(self, *memories: int, values: List[AST] = ()) -> int:
        raise NotImplementedError("Abstract cost not implemented")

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
    constant: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.constant

    @classmethod
    def from_arguments(cls, arguments: int):
        return cls(arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.constant = network_config.get(f"{prefix}-arguments", DEFAULT_COST_COEFF)


@dataclasses.dataclass
class LinearCost(CostingFun):
    intercept: int = 0
    slope: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.intercept + self.slope * memories[0]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept = network_config.get(
            f"{prefix}-arguments-intercept", DEFAULT_COST_COEFF
        )
        self.slope = network_config.get(f"{prefix}-arguments-slope", DEFAULT_COST_COEFF)


@dataclasses.dataclass
class Derived(CostingFun):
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
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(memories[0])


@dataclasses.dataclass
class LinearInY(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(memories[1])


@dataclasses.dataclass
class LinearInMaxYz(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(max(memories[1], memories[2]))


@dataclasses.dataclass
class LiteralInX(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(values[0].literal_cost())


@dataclasses.dataclass
class LinearInZ(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(memories[2])


@dataclasses.dataclass
class AddedSizes(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(sum(memories))


@dataclasses.dataclass
class SubtractedSizes(Derived):
    minimum: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(max(memories[0] - memories[1], self.minimum))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        min = arguments.get("minimum", DEFAULT_COST_COEFF)
        if "minimum" in arguments:
            del arguments["minimum"]
        return cls(
            CostingFun.from_arguments(arguments),
            min,
        )

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model.update_from_network_config(network_config, prefix)
        self.minimum = network_config.get(
            f"{prefix}-arguments-minimum", DEFAULT_COST_COEFF
        )


@dataclasses.dataclass
class MultipliedSizes(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(math.prod(memories))


@dataclasses.dataclass
class MinSize(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(min(memories))


@dataclasses.dataclass
class MaxSize(Derived):
    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(max(memories))


@dataclasses.dataclass
class LinearOnDiagonal(CostingFun):
    model_on_diagonal: LinearCost
    model_off_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        if x == y:
            return self.model_on_diagonal.cost(x)
        return self.model_off_diagonal.cost(x, y)

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        const_model = ConstantCost(arguments["constant"])
        linear_model = LinearCost(arguments["intercept"], arguments["slope"])
        return cls(linear_model, const_model)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_off_diagonal.constant = network_config.get(
            f"{prefix}-arguments-constant", DEFAULT_COST_COEFF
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
    infix (``divideInteger-cpu-arguments-c00``); those still load.
    """
    haskell_prefix = f"{prefix}-arguments-model"
    if any(k.startswith(haskell_prefix + "-") for k in network_config):
        return haskell_prefix
    if isinstance(model, QuadraticInXAndY):
        return prefix
    return haskell_prefix


@dataclasses.dataclass
class ConstAboveDiagonal(CostingFun):
    """``ModelTwoArgumentsConstAboveDiagonal`` (CostingFun/Core.hs:706-715).

    Above the diagonal (``x < y``) the constant, otherwise the inner model.
    """

    model_below_equal_diagonal: CostingFun
    model_above_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        if x < y:
            return self.model_above_diagonal.cost(x, y)
        return self.model_below_equal_diagonal.cost(x, y)

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        model = parse_costing_fun(arguments["model"])
        const = ConstantCost(arguments["constant"])
        return cls(model, const)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_above_diagonal.constant = network_config.get(
            f"{prefix}-arguments-constant", DEFAULT_COST_COEFF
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

    Below the diagonal (``x > y``) the constant, otherwise the inner model.
    """

    model_above_equal_diagonal: CostingFun
    model_below_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        if x > y:
            return self.model_below_diagonal.cost(x, y)
        return self.model_above_equal_diagonal.cost(x, y)

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        model = parse_costing_fun(arguments["model"])
        const = ConstantCost(arguments["constant"])
        return cls(model, const)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_below_diagonal.constant = network_config.get(
            f"{prefix}-arguments-constant", DEFAULT_COST_COEFF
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

    The inner model applied to ``(max x y, min x y)`` on both sides of the
    diagonal; the constant is carried (it is a cost-model parameter) but unused.
    Used by ``divideInteger`` and ``modInteger`` from cost model D on.
    """

    model: CostingFun
    constant: ConstantCost = dataclasses.field(default_factory=lambda: ConstantCost(0))

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        return self.model.cost(max(x, y), min(x, y))

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        return cls(
            parse_costing_fun(arguments["model"]), ConstantCost(arguments["constant"])
        )

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.constant.constant = network_config.get(
            f"{prefix}-arguments-constant", DEFAULT_COST_COEFF
        )
        self.model.update_from_network_config(
            network_config, _nested_model_prefix(self.model, network_config, prefix)
        )


@dataclasses.dataclass
class ConstOffDiagonal(CostingFun):
    """``ModelTwoArgumentsConstOffDiagonal`` (CostingFun/Core.hs:686-695).

    Off the diagonal the constant; on it, the one-argument inner model of ``x``.
    """

    model_on_diagonal: CostingFun
    model_off_diagonal: ConstantCost = dataclasses.field(
        default_factory=lambda: ConstantCost(0)
    )

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        if x != y:
            return self.model_off_diagonal.cost(x, y)
        return self.model_on_diagonal.cost(x)

    @classmethod
    def from_arguments(cls, arguments: Union[Dict[str, Any]]):
        return cls(
            parse_costing_fun(arguments["model"]), ConstantCost(arguments["constant"])
        )

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.model_off_diagonal.constant = network_config.get(
            f"{prefix}-arguments-constant", DEFAULT_COST_COEFF
        )
        self.model_on_diagonal.update_from_network_config(
            network_config,
            _nested_model_prefix(self.model_on_diagonal, network_config, prefix),
        )


@dataclasses.dataclass
class QuadraticInY(CostingFun):
    c0: int = 0
    c1: int = 0
    c2: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.c0 + self.c1 * memories[1] + self.c2 * memories[1] ** 2

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.c0 = network_config.get(f"{prefix}-arguments-c0", DEFAULT_COST_COEFF)
        self.c1 = network_config.get(f"{prefix}-arguments-c1", DEFAULT_COST_COEFF)
        self.c2 = network_config.get(f"{prefix}-arguments-c2", DEFAULT_COST_COEFF)


@dataclasses.dataclass
class QuadraticInZ(CostingFun):
    c0: int = 0
    c1: int = 0
    c2: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.c0 + self.c1 * memories[2] + self.c2 * memories[2] ** 2

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.c0 = network_config.get(f"{prefix}-arguments-c0", DEFAULT_COST_COEFF)
        self.c1 = network_config.get(f"{prefix}-arguments-c1", DEFAULT_COST_COEFF)
        self.c2 = network_config.get(f"{prefix}-arguments-c2", DEFAULT_COST_COEFF)


@dataclasses.dataclass
class QuadraticInXAndY(CostingFun):
    c00: int = 0
    c01: int = 0
    c02: int = 0
    c10: int = 0
    c11: int = 0
    c20: int = 0
    minimum: int = 0

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        poly = (
            self.c00
            + self.c10 * x
            + self.c01 * y
            + +self.c20 * x * x
            + self.c11 * x * y
            + self.c02 * y * y
        )
        return max(poly, self.minimum)

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.c00 = network_config.get(f"{prefix}-arguments-c00", DEFAULT_COST_COEFF)
        self.c10 = network_config.get(f"{prefix}-arguments-c10", DEFAULT_COST_COEFF)
        self.c01 = network_config.get(f"{prefix}-arguments-c01", DEFAULT_COST_COEFF)
        self.c20 = network_config.get(f"{prefix}-arguments-c20", DEFAULT_COST_COEFF)
        self.c11 = network_config.get(f"{prefix}-arguments-c11", DEFAULT_COST_COEFF)
        self.c02 = network_config.get(f"{prefix}-arguments-c02", DEFAULT_COST_COEFF)
        self.minimum = network_config.get(
            f"{prefix}-arguments-minimum", DEFAULT_COST_COEFF
        )


@dataclasses.dataclass
class LiteralInYOrLinearInZ(CostingFun):
    """``ModelThreeArgumentsLiteralInYOrLinearInZ`` (CostingFun/Core.hs:792-798)."""

    intercept: int = 0
    slope: int = 0

    def cost(self, *memories: int, values=()) -> int:
        y = values[1].literal_cost()
        if y == 0:
            return self.intercept + self.slope * memories[2]
        return y

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept = network_config.get(
            f"{prefix}-arguments-intercept", DEFAULT_COST_COEFF
        )
        self.slope = network_config.get(f"{prefix}-arguments-slope", DEFAULT_COST_COEFF)


@dataclasses.dataclass
class LinearInYAndZ(CostingFun):
    intercept: int = 0
    slope1: int = 0
    slope2: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.intercept + self.slope1 * memories[1] + self.slope2 * memories[2]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept = network_config.get(
            f"{prefix}-arguments-intercept", DEFAULT_COST_COEFF
        )
        self.slope1 = network_config.get(
            f"{prefix}-arguments-slope1", DEFAULT_COST_COEFF
        )
        self.slope2 = network_config.get(
            f"{prefix}-arguments-slope2", DEFAULT_COST_COEFF
        )


def _params(network_config: Dict[str, int], prefix: str, *names: str) -> List[int]:
    return [
        network_config.get(f"{prefix}-arguments-{n}", DEFAULT_COST_COEFF) for n in names
    ]


@dataclasses.dataclass
class QuadraticInX(CostingFun):
    """``ModelOneArgumentQuadraticInX``: ``c0 + c1*x + c2*x^2`` (CostingFun/Core.hs:332-345, 357-358)."""

    c0: int = 0
    c1: int = 0
    c2: int = 0

    def cost(self, *memories: int, values=()) -> int:
        x = memories[0]
        return self.c0 + self.c1 * x + self.c2 * x * x

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.c0, self.c1, self.c2 = _params(network_config, prefix, "c0", "c1", "c2")


@dataclasses.dataclass
class LinearInXAndY(CostingFun):
    """``ModelTwoArgumentsLinearInXAndY``: ``intercept + slope1*x + slope2*y`` (CostingFun/Core.hs:672-675)."""

    intercept: int = 0
    slope1: int = 0
    slope2: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.intercept + self.slope1 * memories[0] + self.slope2 * memories[1]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept, self.slope1, self.slope2 = _params(
            network_config, prefix, "intercept", "slope1", "slope2"
        )


@dataclasses.dataclass
class LinearInY2(CostingFun):
    """``ModelTwoArgumentsLinearInY2``: ``intercept + slope*y`` (CostingFun/Core.hs:668-671).

    Its parameters are a ``ModelSubtractedSizes`` record, so it also carries a
    ``minimum``, which the cost ignores.
    """

    intercept: int = 0
    slope: int = 0
    minimum: int = 0

    def cost(self, *memories: int, values=()) -> int:
        return self.intercept + self.slope * memories[1]

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.intercept, self.slope, self.minimum = _params(
            network_config, prefix, "intercept", "slope", "minimum"
        )


@dataclasses.dataclass
class WithInteractionInXAndY(CostingFun):
    """``ModelTwoArgumentsWithInteractionInXAndY``: ``c00 + c10*x + c01*y + c11*x*y``.

    ``evaluateTwoVariableWithInteractionFunction`` (CostingFun/Core.hs:536-552, 732-736).
    """

    c00: int = 0
    c10: int = 0
    c01: int = 0
    c11: int = 0

    def cost(self, *memories: int, values=()) -> int:
        x, y = memories[0], memories[1]
        return self.c10 * x + self.c01 * y + self.c11 * (x * y) + self.c00

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.c00, self.c10, self.c01, self.c11 = _params(
            network_config, prefix, "c00", "c10", "c01", "c11"
        )


@dataclasses.dataclass
class QuadraticInYAndZ(CostingFun):
    """``ModelThreeArgumentsQuadraticInYAndZ``: the two-variable quadratic on ``(y, z)``.

    ``evaluateTwoVariableQuadraticFunction`` (CostingFun/Core.hs:424-438, 809-814).
    """

    c00: int = 0
    c10: int = 0
    c01: int = 0
    c20: int = 0
    c11: int = 0
    c02: int = 0
    minimum: int = 0

    def cost(self, *memories: int, values=()) -> int:
        y, z = memories[1], memories[2]
        poly = (
            self.c00
            + self.c10 * y
            + self.c01 * z
            + self.c20 * y * y
            + self.c11 * y * z
            + self.c02 * z * z
        )
        return max(self.minimum, poly)

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        (
            self.c00,
            self.c10,
            self.c01,
            self.c20,
            self.c11,
            self.c02,
            self.minimum,
        ) = _params(
            network_config, prefix, "c00", "c10", "c01", "c20", "c11", "c02", "minimum"
        )


@dataclasses.dataclass
class ExpModCost(CostingFun):
    """``ModelThreeArgumentsExpModCost`` for ``expModInteger a e m``.

    ``evaluateExpModCostingFunction`` (CostingFun/Core.hs:460-480, 815-820):
    ``cost0 = c00 + c11*e*m + c12*e*m^2`` over the sizes of ``e`` and ``m``,
    plus 50% (``cost0 `dividedBy` 2``) when ``a`` is larger than ``m``.
    """

    coefficient00: int = 0
    coefficient11: int = 0
    coefficient12: int = 0

    def cost(self, *memories: int, values=()) -> int:
        aa, ee, mm = memories[0], memories[1], memories[2]
        cost0 = (
            self.coefficient00
            + self.coefficient11 * ee * mm
            + self.coefficient12 * ee * mm * mm
        )
        if aa <= mm:
            return cost0
        return cost0 + cost0 // 2

    @classmethod
    def from_arguments(cls, arguments: Dict[str, int]):
        return cls(**arguments)

    def update_from_network_config(
        self, network_config: Dict[str, int], prefix: str = ""
    ):
        self.coefficient00, self.coefficient11, self.coefficient12 = _params(
            network_config, prefix, "coefficient00", "coefficient11", "coefficient12"
        )


@dataclasses.dataclass
class LinearInU(Derived):
    """``ModelFourArgumentsLinearInU``: linear in the fourth argument (CostingFun/Core.hs:864-867)."""

    def cost(self, *memories: int, values=()) -> int:
        return self.model.cost(memories[3])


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
        LiteralInX,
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
            cost_model.constant = network_config.get(
                f"{cek_op_name}-exBudget{mode}", DEFAULT_COST_COEFF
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
    are not given keep the variant's default. ``params`` uses the flattened names
    of :func:`default_cost_model_params_for_variant`, as
    :func:`uplc.ledger_api.param_name.to_cost_model_params` produces them.
    """
    merged = default_cost_model_params_for_variant(semvar)
    if params:
        merged.update(params)
    return (
        updated_cek_machine_cost_model_from_network_config(
            cek_machine_cost_model_for_variant(semvar), merged
        ),
        updated_builtin_cost_model_from_network_config(
            builtin_cost_model_for_variant(semvar), merged
        ),
    )
