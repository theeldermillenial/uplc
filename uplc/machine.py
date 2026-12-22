"""
DeBrujin Machine to evaluate UPLC AST
"""

import copy
from dataclasses import replace
from typing import Optional

from .ast import *
from .transformer.unique_variables import UniqueVariableTransformer, FreeVariableError
from .cost_model import CekMachineCostModel, BuiltinCostModel, CekOp, Budget
from . import value as _value
from . import data_codec as _data_codec
from .semantics import (
    BuiltinCaser,
    BuiltinSemanticsVariant,
    DEFAULT_SEMANTICS_VARIANT,
)
from .builtin_semantics import (
    check_unlifting,
    variant_denotation,
    variant_measures,
)

_LOGGER = logging.getLogger(__name__)


@dataclasses.dataclass
class ComputationResult:
    result: Union[AST, Exception]
    logs: List[str]
    cost: Budget


def budget_cost_of_op_on_model(
    model: Union[BuiltinCostModel, CekMachineCostModel],
    op: Union[BuiltInFun, CekOp],
    *args: int,
    values=[],
):
    if op not in model.cpu or op not in model.memory:
        raise RuntimeError(
            f"No cost model entry for builtin {op!r}. "
            f"This builtin may not be available in the selected Plutus version."
        )
    return Budget(
        cpu=model.cpu[op].cost(*args, values=values),
        memory=model.memory[op].cost(*args, values=values),
    )


# --- Argument size measures --------------------------------------------------------
#
# Haskell costs a builtin on ``memoryUsage`` of its *unlifted* arguments, and a
# denotation can wrap an argument in a newtype to pick another measure
# (Note [Alternative memory usage instances], ExMemoryUsage.hs:166-196,
# plutus-core 1.71.0.0). ``Constant.ex_mem`` is the default measure of each
# type; the table below lists the builtins whose denotation uses a wrapper.
# A measure falls back to ``ex_mem`` for an argument of the wrong type, which
# then fails when the builtin runs (Haskell fails it while unlifting).


def _integer_costed_literally(c: AST) -> int:
    """``IntegerCostedLiterally``: ``abs n`` (ExMemoryUsage.hs:305-309)."""
    if isinstance(c, BuiltinInteger):
        return abs(c.value)
    return c.ex_mem()


def _num_bytes_costed_as_num_words(c: AST) -> int:
    """``NumBytesCostedAsNumWords``: ``((abs n - 1) `div` 8) + 1`` (ExMemoryUsage.hs:288-292)."""
    if isinstance(c, BuiltinInteger):
        return (abs(c.value) - 1) // 8 + 1
    return c.ex_mem()


def _int_argument(c: AST) -> int:
    """``ExMemoryUsage Int``: always 1 (ExMemoryUsage.hs:344-346)."""
    return 1


def _value_max_depth(c: AST) -> int:
    """``ValueMaxDepth`` (ExMemoryUsage.hs:472-482)."""
    if isinstance(c, BuiltinValue):
        return _value.max_depth(c.entries)
    return c.ex_mem()


def _value_outer_depth(c: AST) -> int:
    """``ValueOuterDepth`` (ExMemoryUsage.hs:443-451)."""
    if isinstance(c, BuiltinValue):
        return _value.outer_depth(c.entries)
    return c.ex_mem()


def _value_outer_size(c: AST) -> int:
    """``ValueOuterSize``: the number of currencies (ExMemoryUsage.hs:428-432)."""
    if isinstance(c, BuiltinValue):
        return len(c.entries)
    return c.ex_mem()


def _data_node_count(c: AST) -> int:
    """``DataNodeCount`` (ExMemoryUsage.hs:400-413)."""
    if isinstance(c, PlutusData):
        return _data_codec.node_count(c)
    return c.ex_mem()


#: Per builtin, the measure of each argument position (``None``: ``ex_mem``).
#: From the argument types of each denotation in PlutusCore/Default/Builtins.hs.
BUILTIN_ARGUMENT_MEASURES = {
    # replicateByteD :: NumBytesCostedAsNumWords -> Word8 -> ... (Builtins.hs:2248-2254)
    BuiltInFun.ReplicateByte: (_num_bytes_costed_as_num_words, None),
    # dropListDenotation :: IntegerCostedLiterally -> ... (Builtins.hs:2346-2349)
    BuiltInFun.DropList: (_integer_costed_literally, None),
    # indexArrayDenotation :: SomeConstant uni (Vector a) -> Int -> ... (Builtins.hs:2414)
    BuiltInFun.IndexArray: (None, _int_argument),
    # insertCoinDenotation :: ... -> ValueMaxDepth -> ... (Builtins.hs:2445-2450)
    BuiltInFun.InsertCoin: (None, None, None, _value_max_depth),
    # lookupCoinDenotation :: ... -> ValueMaxDepth -> Integer (Builtins.hs:2458)
    BuiltInFun.LookupCoin: (None, None, _value_max_depth),
    # unValueDataDenotation :: DataNodeCount -> ... (Builtins.hs:2487)
    BuiltInFun.UnValueData: (_data_node_count,),
    # keepPoliciesDenotation / dropPoliciesDenotation :: [ByteString] -> ValueOuterDepth -> ...
    # (Builtins.hs:2532, 2539)
    # policiesDenotation :: ValueOuterSize -> [ByteString] (Builtins.hs:2517-2523)
    BuiltInFun.Policies: (_value_outer_size,),
    BuiltInFun.KeepPolicies: (None, _value_outer_depth),
    BuiltInFun.DropPolicies: (None, _value_outer_depth),
}


def argument_sizes(
    builtin: BuiltInFun,
    arguments,
    semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
) -> List[int]:
    """The sizes a builtin's costing function is applied to.

    The measures can depend on the semantics variant
    (:func:`uplc.builtin_semantics.variant_measures`).
    """
    measures = variant_measures(builtin, semantics_variant)
    if measures is None:
        measures = BUILTIN_ARGUMENT_MEASURES.get(builtin)
    if measures is None:
        return [arg.ex_mem() for arg in arguments]
    return [
        (m(arg) if m is not None else arg.ex_mem())
        for m, arg in zip(measures, arguments)
    ]


#: ``maxBound :: SatInt``: ``ExCPU`` and ``ExMemory`` are saturating ``Int64``s
#: (``Data.SatInt``; ExMemory.hs:40-72 of plutus-core 1.71.0.0), so a spent
#: budget never reads more than this.
SAT_INT_MAX = (1 << 63) - 1


def _saturate(b: Budget) -> Budget:
    """The spent budget as Haskell reports it: each component capped at ``maxBound``.

    Costs are non-negative, so the saturating sum Haskell accumulates equals the
    exact sum capped once at the end.
    """
    return Budget(cpu=min(b.cpu, SAT_INT_MAX), memory=min(b.memory, SAT_INT_MAX))


AST_TO_CEK_OP_MAP = {
    Constant: CekOp.Const,
    Program: CekOp.Startup,
    Variable: CekOp.Var,
    BoundStateLambda: CekOp.Lam,
    ForcedBuiltIn: CekOp.Builtin,
    BoundStateDelay: CekOp.Delay,
    Force: CekOp.Force,
    Apply: CekOp.Apply,
    Constr: CekOp.Constr,
    Case: CekOp.Case,
}


def transfer_arg_stack(args: List[AST], context: Context) -> Context:
    if not args:
        return context
    return transfer_arg_stack(args[:-1], FrameApplyFunArg(args[-1], context))


class Machine:
    """The CEK machine (``UntypedPlutusCore.Evaluation.Machine.Cek.Internal``).

    :param semantics_variant: the builtin semantics variant
        (``BuiltinSemanticsVariant DefaultFun``); pick the matching cost models
        with :func:`uplc.cost_model.builtin_cost_model_for_variant` and
        :func:`uplc.cost_model.cek_machine_cost_model_for_variant`.
    :param builtin_caser: how ``case`` treats builtin values
        (``CaserBuiltin``); ``None`` selects it from the program version as
        ``defaultCaserBuiltinFor newestPV`` does, which is what the plutus
        conformance runner and the ``uplc`` executable use.
    """

    def __init__(
        self,
        budget: Budget,
        cek_machine_cost_model: CekMachineCostModel,
        builtin_cost_model: BuiltinCostModel,
        slippage: int = 5,
        semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
        builtin_caser: Optional[BuiltinCaser] = None,
    ):
        self.budget = budget
        self.unbudgeted_steps = defaultdict(int)
        self.cek_machine_cost_model = cek_machine_cost_model
        self.builtin_cost_model = builtin_cost_model
        self.slippage = slippage
        self.semantics_variant = BuiltinSemanticsVariant(semantics_variant)
        self.builtin_caser = builtin_caser

    # Cost methods

    def spend_budget(self, budget: Budget):
        self.remaining_budget -= budget
        if self.remaining_budget.exhausted():
            raise RuntimeError("Exhausted budget")

    def step_and_maybe_spend(self, term: AST):
        step = [op for ast, op in AST_TO_CEK_OP_MAP.items() if isinstance(term, ast)][0]
        self.unbudgeted_steps[step] += 1
        self.unbudgeted_steps[None] += 1
        if self.unbudgeted_steps[None] >= self.slippage:
            self.spend_unbudgeted_steps()

    def spend_unbudgeted_steps(self):
        for cek_op in CekOp:
            self.spend_budget(
                self.unbudgeted_steps[cek_op]
                * budget_cost_of_op_on_model(self.cek_machine_cost_model, cek_op, 0)
            )
        self.unbudgeted_steps = defaultdict(int)

    # Compute methods

    def eval(self, program: Program):
        try:
            program = UniqueVariableTransformer().visit(program)
        except FreeVariableError as e:
            return ComputationResult(
                e,
                [],
                Budget(0, 0),
            )
        self.remaining_budget = copy.copy(self.budget)
        self.logs = []
        caser = self.builtin_caser
        if caser is None:
            from .ledger_api.machine_parameters import caser_for
            from .ledger_api.protocol_versions import newest_pv

            caser = caser_for(newest_pv, program.version)
        self._caser = caser
        stack = [
            Compute(
                NoFrame(),
                frozendict.frozendict(),
                program.term,
            )
        ]
        self.spend_budget(
            budget_cost_of_op_on_model(self.cek_machine_cost_model, CekOp.Startup, 0)
        )

        try:
            while stack:
                step = stack.pop()
                if isinstance(step, Compute):
                    stack.append(self.compute(step.term, step.ctx, step.env))
                elif isinstance(step, Return):
                    stack.append(self.return_compute(step.context, step.value))
                elif isinstance(step, Done):
                    stack.append(step.term)
                    break
            self.spend_unbudgeted_steps()
            res = stack.pop()
        except Exception as e:
            res = e
            if not isinstance(res, RuntimeError):
                _LOGGER.error(f"Error during execution: {e}", exc_info=True)

        return ComputationResult(
            res,
            self.logs,
            _saturate(self.budget - self.remaining_budget),
        )

    def compute(self, term: AST, context: Context, state: frozendict.frozendict):
        if isinstance(term, Error):
            raise RuntimeError(f"Execution called Error")
        self.step_and_maybe_spend(term)
        if isinstance(term, Constant):
            return Return(context, term)
        elif isinstance(term, BoundStateLambda):
            return Return(
                context,
                BoundStateLambda(term.var_name, term.term, term.state | state),
            )
        elif isinstance(term, BoundStateDelay):
            return Return(context, BoundStateDelay(term.term, term.state | state))
        elif isinstance(term, Force):
            return Compute(
                FrameForce(
                    context,
                ),
                state,
                term.term,
            )
        elif isinstance(term, ForcedBuiltIn):
            return Return(context, term)
        elif isinstance(term, Apply):
            return Compute(
                FrameApplyArg(
                    state,
                    term.x,
                    context,
                ),
                state,
                term.f,
            )
        elif isinstance(term, Variable):
            try:
                return Return(context, state[term.name])
            except KeyError as e:
                _LOGGER.error(
                    f"Access to uninitialized variable {term.name} in {term.dumps()}"
                )
                raise e
        elif isinstance(term, Constr):
            if term.fields:
                return Compute(
                    FrameConstr(
                        state,
                        term.tag,
                        term.fields[1:],
                        [],
                        context,
                    ),
                    state,
                    term.fields[0],
                )
            else:
                return Return(
                    context,
                    term,
                )
        elif isinstance(term, Case):
            return Compute(
                FrameCases(
                    state,
                    term.branches,
                    context,
                ),
                state,
                term.scrutinee,
            )
        raise NotImplementedError(f"Invalid term to compute: {term}")

    def return_compute(self, context, value):
        if isinstance(context, FrameApplyFun):
            return self.apply_evaluate(context.ctx, context.fun, value)
        elif isinstance(context, FrameApplyFunArg):
            return self.apply_evaluate(context.ctx, value, context.arg)
        elif isinstance(context, FrameApplyArg):
            return Compute(
                FrameApplyFun(
                    value,
                    context.ctx,
                ),
                context.env,
                context.term,
            )
        elif isinstance(context, FrameForce):
            return self.force_evaluate(context.ctx, value)
        elif isinstance(context, NoFrame):
            term = value
            return Done(term)
        elif isinstance(context, FrameConstr):
            resolved_fields = context.resolved_fields + [value]
            if context.fields:
                return Compute(
                    replace(
                        context,
                        fields=context.fields[1:],
                        resolved_fields=resolved_fields,
                    ),
                    context.env,
                    context.fields[0],
                )
            else:
                return Return(
                    context.ctx,
                    Constr(context.tag, resolved_fields),
                )
        elif isinstance(context, FrameCases):
            # SOP (Sum-of-Products) case for constant types.
            # Haskell ref: UntypedPlutusCore.Evaluation.Machine.Cek.Internal
            #   caseOfSopConstant
            #
            # Each built-in type has a fixed number of constructors (n_ctors).
            # If len(branches) > n_ctors → evaluation failure.
            # If tag >= len(branches) → evaluation failure.
            n_ctors = None
            if isinstance(value, Constr):
                tag, fields = value.tag, value.fields
            elif (
                isinstance(value, Constant) and self._caser == BuiltinCaser.UNAVAILABLE
            ):
                # unavailableCaserBuiltin (PlutusCore/Builtin/Case.hs:63-67)
                raise RuntimeError(
                    "'case' on values of built-in types is not supported in this protocol version"
                )
            elif isinstance(value, PlutusData):
                # caseBuiltinData (PlutusCore/Default/Universe.hs:1035-1048), only
                # with caseBuiltin; caseBuiltinNoData fails (Universe.hs:1027-1033).
                if self._caser != BuiltinCaser.FULL:
                    raise RuntimeError("Casing on data is not supported")
                if not isinstance(value, PlutusConstr):
                    raise RuntimeError(
                        "Casing on data only supports Data.Constr values"
                    )
                tag = value.constructor
                fields = [BuiltinList(list(value.fields), PlutusData())]
            elif isinstance(value, BuiltinBool):
                # SOP: False=0, True=1, no fields
                n_ctors = 2
                tag, fields = (1 if value.value else 0), []
            elif isinstance(value, BuiltinUnit):
                # SOP: ()=0, no fields
                n_ctors = 1
                tag, fields = 0, []
            elif isinstance(value, BuiltinInteger):
                # SOP: integer N → tag N, no fields. Negative → failure.
                if value.value < 0:
                    raise RuntimeError("Negative integer in case scrutinee")
                tag, fields = value.value, []
            elif isinstance(value, BuiltinPair):
                # SOP: (a,b)=0, fields [a, b]
                n_ctors = 1
                tag, fields = 0, [value.l_value, value.r_value]
            elif isinstance(value, BuiltinList):
                # SOP: Cons=0 (fields [head, tail]), Nil=1 (no fields)
                # Note: reversed from Haskell ADT order — built-in list
                # SOP puts Cons first per CIP-85/Plutus conformance suite.
                n_ctors = 2
                if len(value.values) == 0:
                    tag, fields = 1, []
                else:
                    tag, fields = 0, [
                        value.values[0],
                        BuiltinList(list(value.values[1:]), value.sample_value),
                    ]
            else:
                raise RuntimeError("Scrutinized non-constr in case")
            if n_ctors is not None and len(context.branches) > n_ctors:
                raise RuntimeError(
                    f"Too many case branches: {len(context.branches)} "
                    f"for type with {n_ctors} constructors"
                )
            try:
                branch = context.branches[tag]
            except IndexError as e:
                raise RuntimeError("No branch provided for constr tag") from None
            return Compute(
                transfer_arg_stack(fields, context.ctx),
                context.env,
                branch,
            )
        raise NotImplementedError(f"Invalid context to return compute: {context}")

    def apply_evaluate(self, context, function, argument):
        if isinstance(function, BoundStateLambda):
            return Compute(
                context,
                function.state | {function.var_name: argument},
                function.term,
            )
        if isinstance(function, ForcedBuiltIn):
            eval_fun = BuiltInFunEvalMap.get(function.builtin)
            if eval_fun is None:
                # Decodable and parseable, but uplc has no denotation for it yet.
                raise NotImplementedError(
                    f"builtin {function.builtin.name} is not implemented in uplc"
                )
            needs_forces = BuiltInFunForceMap[function.builtin]
            if function.applied_forces == needs_forces:
                if eval_fun.__code__.co_argcount == len(function.bound_arguments) + 1:
                    arguments = [*function.bound_arguments, argument]
                    # Deferred unlifting: the arguments are unlifted at
                    # saturation (PlutusCore/Builtin/Meaning.hs:231-260); a
                    # failure is an evaluation failure.
                    check_unlifting(function.builtin, arguments, self.semantics_variant)
                    cost = budget_cost_of_op_on_model(
                        self.builtin_cost_model,
                        function.builtin,
                        *argument_sizes(
                            function.builtin, arguments, self.semantics_variant
                        ),
                        values=arguments,
                    )
                    self.spend_budget(cost)
                    if function.builtin == BuiltInFun.Trace:
                        # Hack to add this side effect to the machine
                        self.logs.append(arguments[0].value)
                    eval_fun = (
                        variant_denotation(function.builtin, self.semantics_variant)
                        or eval_fun
                    )
                    try:
                        res = eval_fun(*arguments)
                    except Exception as e:
                        raise RuntimeError(
                            f"Error when evaluating builtin {function.builtin} on arguments {arguments}"
                        ) from e
                else:
                    res = ForcedBuiltIn(
                        function.builtin,
                        function.applied_forces,
                        function.bound_arguments + [argument],
                    )
                return Return(context, res)
        raise RuntimeError(f"Tried to apply arguments to improper object: {function}")

    def force_evaluate(self, context, value):
        if isinstance(value, BoundStateDelay):
            return Compute(context, value.state, value.term)
        if isinstance(value, ForcedBuiltIn):
            needs_forces = BuiltInFunForceMap[value.builtin]
            if value.applied_forces < needs_forces:
                res = ForcedBuiltIn(
                    value.builtin, value.applied_forces + 1, value.bound_arguments
                )
                # Theoretically we could check if the builtin requires 0 arguments, but this is not the case for any function
                return Return(context, res)
        raise RuntimeError(f"Forcing an unforceable object: {context}")
