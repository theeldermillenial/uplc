"""The CEK machine that evaluates UPLC programs.

Haskell: ``UntypedPlutusCore.Evaluation.Machine.Cek.Internal`` (plutus-core
1.71.0.0), with the budgeting of ``Cek.ExBudgetMode`` (``restricting``) and
the errors of ``PlutusCore.Evaluation.Machine.Exception``
(:mod:`uplc.evaluation_exception`). The machine, the compile pass in front of
it and discharge are iterative, so a term of any depth evaluates as in
Haskell instead of raising ``RecursionError``.
"""

from typing import List, Optional, Tuple, Union

from .ast import *
from . import ralist
from .transformer.unique_variables import FreeVariableError
from .cost_model import CekMachineCostModel, BuiltinCostModel, CekOp, Budget
from . import value as _value
from . import data_codec as _data_codec
from .evaluation_exception import (
    CekCaseBuiltinError,
    CekEvaluationException,
    CekEvaluationFailure,
    CekOutOfExError,
    BuiltinTermArgumentExpectedMachineError,
    ForcedCause,
    MissingCaseBranchMachineError,
    NonConstrScrutinizedMachineError,
    NonFunctionalApplicationMachineError,
    NonPolymorphicInstantiationMachineError,
    OpenTermEvaluatedMachineError,
    UnexpectedBuiltinTermArgumentMachineError,
    UnliftingMachineError,
)
from .semantics import (
    BuiltinCaser,
    BuiltinSemanticsVariant,
    DEFAULT_SEMANTICS_VARIANT,
)
from .builtin_semantics import (
    UnliftingError,
    check_after_costing,
    unlift_arguments,
    variant_denotation,
    variant_measures,
)
from . import ex_memory_usage as _exmem
from .cost_stream import sum_cost_stream, zip_cost_stream
from .sat_int import MAX_BOUND, from_integer

#: ``defaultSlippage`` (Cek/Internal.hs:420-421): the number of machine steps
#: whose cost accumulates before it is spent.
DEFAULT_SLIPPAGE = 200

_NO_RESULT = object()


def budget_cost_of_op_on_model(
    model: Union[BuiltinCostModel, CekMachineCostModel],
    op: Union[BuiltInFun, CekOp],
    *args: int,
):
    """The total cost of ``op`` for single-element argument sizes ``args``."""
    if op not in model.cpu or op not in model.memory:
        raise RuntimeError(
            f"No cost model entry for builtin {op!r}. "
            f"This builtin may not be available in the selected Plutus version."
        )
    return Budget(
        cpu=model.cpu[op].cost(*args),
        memory=model.memory[op].cost(*args),
    )


# --- Argument size measures --------------------------------------------------------
#
# Haskell costs a builtin on ``memoryUsage`` of its *unlifted* arguments, and a
# denotation can wrap an argument in a newtype to pick another measure
# (Note [Alternative memory usage instances], ExMemoryUsage.hs, plutus-core
# 1.71.0.0). :func:`uplc.ex_memory_usage.memory_usage` is the default measure;
# the table below lists the builtins whose denotation uses a wrapper.
# An argument of the wrong concrete type fails before it is measured
# (``unlift_arguments``); a ``SomeConstant`` argument of the wrong shape is
# measured by the default ``memoryUsage``, as Haskell measures any constant,
# and the denotation then fails on it.

#: Per builtin, the measure of each argument position (``None``: ``memoryUsage``).
#: From the argument types of each denotation in PlutusCore/Default/Builtins.hs.
BUILTIN_ARGUMENT_MEASURES = {
    # integerToByteStringDenotation :: Bool -> NumBytesCostedAsNumWords -> Integer -> ...
    # (Builtins.hs:2112-2116)
    BuiltInFun.IntegerToByteString: (None, _exmem.num_bytes_costed_as_num_words, None),
    # replicateByteD :: NumBytesCostedAsNumWords -> Word8 -> ... (Builtins.hs:2249-2250)
    BuiltInFun.ReplicateByte: (_exmem.num_bytes_costed_as_num_words, _exmem.one),
    # dropListDenotation :: IntegerCostedLiterally -> ... (Builtins.hs:2346-2349)
    BuiltInFun.DropList: (_exmem.integer_costed_literally, None),
    # indexArrayDenotation :: SomeConstant uni (Vector a) -> Int -> ... (Builtins.hs:2414)
    BuiltInFun.IndexArray: (None, _exmem.one),
    # insertCoinDenotation :: ... -> ValueMaxDepth -> ... (Builtins.hs:2445-2451)
    BuiltInFun.InsertCoin: (None, None, None, _exmem.value_max_depth),
    # lookupCoinDenotation :: ... -> ValueMaxDepth -> Integer (Builtins.hs:2458-2459)
    BuiltInFun.LookupCoin: (None, None, _exmem.value_max_depth),
    # unValueDataDenotation :: DataNodeCount -> ... (Builtins.hs:2487-2488)
    BuiltInFun.UnValueData: (_exmem.data_node_count,),
    # policiesDenotation :: ValueOuterSize -> [ByteString] (Builtins.hs:2518-2519)
    BuiltInFun.Policies: (_exmem.value_outer_size,),
    # keepPolicies / dropPolicies :: [ByteString] -> ValueOuterDepth -> ...
    # (Builtins.hs:2532-2533 and the dropPolicies denotation after it)
    BuiltInFun.KeepPolicies: (None, _exmem.value_outer_depth),
    BuiltInFun.DropPolicies: (None, _exmem.value_outer_depth),
}


def _measures(builtin: BuiltInFun, semantics_variant: BuiltinSemanticsVariant):
    measures = variant_measures(builtin, semantics_variant)
    if measures is None:
        measures = BUILTIN_ARGUMENT_MEASURES.get(builtin)
    return measures


def argument_streams(
    builtin: BuiltInFun,
    arguments,
    semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
):
    """Lazy size streams of a builtin's arguments, one thunk per argument.

    Haskell computes ``memoryUsage`` lazily and shares it between the CPU and
    the memory costing function (``onMemoryUsages``, CostingFun/Core.hs:71-93):
    each thunk computes its stream once, and only if a costing function asks.
    """
    measures = _measures(builtin, semantics_variant)
    thunks = []
    for i, arg in enumerate(arguments):
        m = measures[i] if measures is not None and i < len(measures) else None
        thunks.append(_LazySize(m or _exmem.memory_usage, arg))
    return thunks


class _LazySize:
    __slots__ = ("_measure", "_arg", "_stream")

    def __init__(self, measure, arg):
        self._measure = measure
        self._arg = arg
        self._stream = None

    def __call__(self):
        if self._stream is None:
            self._stream = self._measure(self._arg)
        return self._stream


def argument_sizes(
    builtin: BuiltInFun,
    arguments,
    semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
) -> List[int]:
    """The summed sizes (``sumCostStream``) a builtin's costing function sees.

    The measures can depend on the semantics variant
    (:func:`uplc.builtin_semantics.variant_measures`).
    """
    return [
        sum_cost_stream(t())
        for t in argument_streams(builtin, arguments, semantics_variant)
    ]


def builtin_budget_stream(
    model: BuiltinCostModel,
    builtin: BuiltInFun,
    arguments,
    semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
) -> List[Tuple[int, int]]:
    """The ``ExBudgetStream`` of a saturated builtin application.

    ``runCostingFun<N>Arguments`` (CostingFun/Core.hs): the CPU and memory
    costing functions run on the shared argument size streams, and their
    streams are zipped (``zipCostStream``).
    """
    if builtin not in model.cpu or builtin not in model.memory:
        raise RuntimeError(
            f"No cost model entry for builtin {builtin!r}. "
            f"This builtin may not be available in the selected Plutus version."
        )
    sizes = argument_streams(builtin, arguments, semantics_variant)
    return zip_cost_stream(
        model.cpu[builtin].stream(*sizes), model.memory[builtin].stream(*sizes)
    )


#: ``maxBound :: SatInt``: ``ExCPU`` and ``ExMemory`` are saturating ``Int64``s
#: (``Data.SatInt``; ExMemory.hs of plutus-core 1.71.0.0).
SAT_INT_MAX = MAX_BOUND


# =====================================================================================
# The CEK machine
#
# Haskell: UntypedPlutusCore.Evaluation.Machine.Cek.Internal (plutus-core 1.71.0.0,
# untyped-plutus-core/src/UntypedPlutusCore/Evaluation/Machine/Cek/Internal.hs,
# written ``Internal.hs`` below). The machine runs on de Bruijn-indexed terms
# (``NTerm``, Haskell's ``Term NamedDeBruijn``) with an environment that is a
# skew-binary random-access list (``CekValEnv``, :mod:`uplc.ralist`).
#
# Nothing in this module recurses on the term, the environment or a value, so
# terms of any depth evaluate (or fail) as the Haskell machine does: the
# compile pass, the machine loop, discharge and the result printer all use
# explicit stacks.
# =====================================================================================


# --- Terms (``NTerm``) ---------------------------------------------------------------
#
# The compile pass turns the named AST into these. ``k`` is the node kind the
# machine dispatches on; the order of the step kinds is Haskell's ``StepKind``
# (Internal.hs:208-217), which is also the order the accumulated budget is
# spent in (``spendAccumulatedBudget``).

K_CONST, K_VAR, K_LAM, K_APPLY, K_DELAY, K_FORCE, K_BUILTIN, K_CONSTR, K_CASE = range(9)
K_ERROR = 9
_NUM_STEP_KINDS = 9

#: ``StepKind`` -> the cost-model entry of its step cost (``cekStepCost``).
_STEP_KIND_OPS = (
    CekOp.Const,
    CekOp.Var,
    CekOp.Lam,
    CekOp.Apply,
    CekOp.Delay,
    CekOp.Force,
    CekOp.Builtin,
    CekOp.Constr,
    CekOp.Case,
)


class TTerm:
    __slots__ = ()
    k = -1


class TVar(TTerm):
    """``Var (NamedDeBruijn name index)``; ``index`` 0 is never bound (an open term)."""

    __slots__ = ("index", "name")
    k = K_VAR

    def __init__(self, index: int, name: str):
        self.index = index
        self.name = name


class TLam(TTerm):
    __slots__ = ("name", "body")
    k = K_LAM

    def __init__(self, name: str, body: TTerm):
        self.name = name
        self.body = body


class TDelay(TTerm):
    __slots__ = ("body",)
    k = K_DELAY

    def __init__(self, body: TTerm):
        self.body = body


class TForce(TTerm):
    __slots__ = ("body",)
    k = K_FORCE

    def __init__(self, body: TTerm):
        self.body = body


class TApply(TTerm):
    __slots__ = ("fun", "arg")
    k = K_APPLY

    def __init__(self, fun: TTerm, arg: TTerm):
        self.fun = fun
        self.arg = arg


class TConst(TTerm):
    __slots__ = ("value",)
    k = K_CONST

    def __init__(self, value: Constant):
        self.value = value


class TBuiltin(TTerm):
    __slots__ = ("fun",)
    k = K_BUILTIN

    def __init__(self, fun: BuiltInFun):
        self.fun = fun


class TError(TTerm):
    __slots__ = ()
    k = K_ERROR


class TConstr(TTerm):
    __slots__ = ("tag", "fields")
    k = K_CONSTR

    def __init__(self, tag: int, fields: tuple):
        self.tag = tag
        self.fields = fields


class TCase(TTerm):
    __slots__ = ("scrutinee", "branches")
    k = K_CASE

    def __init__(self, scrutinee: TTerm, branches: tuple):
        self.scrutinee = scrutinee
        self.branches = branches


_T_ERROR = TError()


# --- Values (``CekValue``, Internal.hs:289-321) ----------------------------------------
#
# A constant is its own value (``VCon``). The other values subclass ``AST`` so
# the builtin denotations, which take ``AST`` arguments, accept them as
# polymorphic arguments; their memory usage is 1 (``ExMemoryUsage (CekValue ..)``,
# Internal.hs:768-776).


class CekValue(AST):
    __slots__ = ()

    def ex_mem(self) -> int:
        return 1

    def dumps(self, dialect=UPLCDialect.Plutus) -> str:
        return discharge_value(self).dumps(dialect=dialect)

    def __repr__(self) -> str:
        # Never print the environment: it can be arbitrarily large and deep.
        return f"<{type(self).__name__}>"


class VDelay(CekValue):
    """``VDelay body env``."""

    __slots__ = ("body", "env")

    def __init__(self, body: TTerm, env):
        self.body = body
        self.env = env


class VLamAbs(CekValue):
    """``VLamAbs name body env``."""

    __slots__ = ("name", "body", "env")

    def __init__(self, name: str, body: TTerm, env):
        self.name = name
        self.body = body
        self.env = env


class VBuiltin(CekValue):
    """``VBuiltin fun term runtime``: a builtin applied to ``forces`` forces and ``args``.

    Haskell keeps the discharged term of the partial application and builds it
    lazily; here the term is rebuilt from ``args`` when the value is
    discharged, which gives the same term.
    """

    __slots__ = ("fun", "forces", "args")

    def __init__(self, fun: BuiltInFun, forces: int, args: tuple):
        self.fun = fun
        self.forces = forces
        self.args = args


class VConstr(CekValue):
    """``VConstr tag args``."""

    __slots__ = ("tag", "fields")

    def __init__(self, tag: int, fields: tuple):
        self.tag = tag
        self.fields = fields


# --- Contexts (``Context``, Internal.hs:724-751) -----------------------------------------
#
# The context is a linked list of frames ending in ``None`` (``NoFrame``).

F_AWAIT_ARG, F_AWAIT_FUN_TERM, F_AWAIT_FUN_VALUE, F_FORCE, F_CONSTR, F_CASES = range(6)


class _Frame:
    __slots__ = ("k", "ctx")


class FrameAwaitArg(_Frame):
    """``FrameAwaitArg fun``: ``[V _]``."""

    __slots__ = ("fun",)

    def __init__(self, fun, ctx):
        self.k = F_AWAIT_ARG
        self.fun = fun
        self.ctx = ctx


class FrameAwaitFunTerm(_Frame):
    """``FrameAwaitFunTerm env arg``: ``[_ (M, env)]``."""

    __slots__ = ("env", "arg")

    def __init__(self, env, arg: TTerm, ctx):
        self.k = F_AWAIT_FUN_TERM
        self.env = env
        self.arg = arg
        self.ctx = ctx


class FrameAwaitFunValue(_Frame):
    """One argument of ``FrameAwaitFunValueN`` / ``FrameAwaitFunConN``: ``[_ V]``."""

    __slots__ = ("arg",)

    def __init__(self, arg, ctx):
        self.k = F_AWAIT_FUN_VALUE
        self.arg = arg
        self.ctx = ctx


class FrameForce(_Frame):
    """``FrameForce``: ``(force _)``."""

    __slots__ = ()

    def __init__(self, ctx):
        self.k = F_FORCE
        self.ctx = ctx


class FrameConstr(_Frame):
    """``FrameConstr env tag todo done``: ``(constr i V0 .. Vj-1 _ Nj .. Nn)``."""

    __slots__ = ("env", "tag", "todo", "next", "done")

    def __init__(self, env, tag: int, todo: tuple, nxt: int, done: list, ctx):
        self.k = F_CONSTR
        self.env = env
        self.tag = tag
        self.todo = todo
        self.next = nxt
        self.done = done
        self.ctx = ctx


class FrameCases(_Frame):
    """``FrameCases env branches``: ``(case _ C0 .. Cn)``."""

    __slots__ = ("env", "branches")

    def __init__(self, env, branches: tuple, ctx):
        self.k = F_CASES
        self.env = env
        self.branches = branches
        self.ctx = ctx


def _push_args(fields, ctx):
    """``FrameAwaitFunValueN``: apply the next computed term to ``fields`` in order."""
    for v in reversed(fields):
        ctx = FrameAwaitFunValue(v, ctx)
    return ctx


# --- Compiling the named AST to de Bruijn terms (``deBruijnTerm``) ------------------------

_C_LEAVE = 0  # leave a binder scope: (tag, name, substituted names)
_C_DELAY = 1
_C_FORCE = 2
_C_APPLY = 3
_C_CONSTR = 4
_C_CASE = 5
_C_BUILTIN = 6
_C_LAM = 7


class _Subst:
    """A captured variable of a legacy ``BoundStateLambda``/``BoundStateDelay``.

    Such a closure's state holds closed values; the compile pass substitutes
    them (as ``discharge`` does).
    """

    __slots__ = ("ast",)

    def __init__(self, ast: AST):
        self.ast = ast


def compile_term(term: AST, free_names: str = "error") -> TTerm:
    """The de Bruijn term of a named term, without recursion.

    Haskell: ``deBruijnTerm`` (``UntypedPlutusCore.DeBruijn``), which the
    ``uplc`` executable and the conformance runner apply before evaluating.

    :param free_names: what an unbound variable becomes. ``"error"``: raise
        :class:`FreeVariableError`. This is ``deBruijnTerm``'s
        ``FreeVariableError`` for a named program, and the ledger's scope check
        (``checkScope`` in ``mkTermToEvaluate``, plutus-ledger-api
        PlutusLedgerApi/Common/Eval.hs:130-131: a ``DeBruijnError`` before any
        budget is spent) for the ``free_<i>`` names
        :func:`uplc.flat_decoder.decode_program` gives unbound indices under
        ``allow_free``. ``"keep"``: leave it open (only for discharging legacy
        closures); the machine fails on it with
        ``OpenTermEvaluatedMachineError`` if it is looked up.
    """
    scope: dict = {}
    depth = 0
    out: list = []
    stack: list = [term]
    append = stack.append
    while stack:
        t = stack.pop()
        if type(t) is tuple:
            op = t[0]
            if op == _C_LEAVE:
                if t[1] is not None:
                    scope[t[1]].pop()
                    depth -= 1
                for name in t[2]:
                    scope[name].pop()
                continue
            if op == _C_LAM:
                out.append(TLam(t[1], out.pop()))
            elif op == _C_DELAY:
                out.append(TDelay(out.pop()))
            elif op == _C_FORCE:
                out.append(TForce(out.pop()))
            elif op == _C_APPLY:
                x = out.pop()
                out.append(TApply(out.pop(), x))
            elif op == _C_CONSTR:
                n = t[2]
                fields = tuple(out[len(out) - n :]) if n else ()
                del out[len(out) - n :]
                out.append(TConstr(t[1], fields))
            elif op == _C_CASE:
                n = t[1]
                branches = tuple(out[len(out) - n :]) if n else ()
                del out[len(out) - n :]
                out.append(TCase(out.pop(), branches))
            elif op == _C_BUILTIN:
                fun, forces, n = t[1], t[2], t[3]
                args = out[len(out) - n :] if n else []
                del out[len(out) - n :]
                b: TTerm = TBuiltin(fun)
                for _ in range(forces):
                    b = TForce(b)
                for a in args:
                    b = TApply(b, a)
                out.append(b)
            continue
        if isinstance(t, Constant):
            out.append(TConst(t))
        elif isinstance(t, Variable):
            entries = scope.get(t.name)
            if entries:
                e = entries[-1]
                if type(e) is int:
                    out.append(TVar(depth - e + 1, t.name))
                else:
                    # A substituted closed value: compile it in place.
                    append(e.ast)
            elif free_names == "keep":
                out.append(TVar(0, t.name))
            else:
                raise FreeVariableError(f"Variable {t.name} is never assigned")
        elif isinstance(t, BoundStateLambda):
            subst = _enter_state(scope, t.state)
            depth += 1
            scope.setdefault(t.var_name, []).append(depth)
            append((_C_LEAVE, t.var_name, subst))
            append((_C_LAM, t.var_name))
            append(t.term)
        elif isinstance(t, BoundStateDelay):
            subst = _enter_state(scope, t.state)
            append((_C_LEAVE, None, subst))
            append((_C_DELAY,))
            append(t.term)
        elif isinstance(t, Apply):
            append((_C_APPLY,))
            append(t.x)
            append(t.f)
        elif isinstance(t, Force):
            append((_C_FORCE,))
            append(t.term)
        elif isinstance(t, ForcedBuiltIn):
            args = t.bound_arguments
            append((_C_BUILTIN, t.builtin, t.applied_forces, len(args)))
            for a in reversed(args):
                append(a)
        elif isinstance(t, Error):
            out.append(_T_ERROR)
        elif isinstance(t, Constr):
            append((_C_CONSTR, t.tag, len(t.fields)))
            for f in reversed(t.fields):
                append(f)
        elif isinstance(t, Case):
            append((_C_CASE, len(t.branches)))
            for b in reversed(t.branches):
                append(b)
            append(t.scrutinee)
        elif isinstance(t, Program):
            append(t.term)
        else:
            raise TypeError(f"not a UPLC term: {type(t).__name__}")
    (result,) = out
    return result


def _enter_state(scope: dict, state) -> tuple:
    if not state:
        return ()
    for name, value in state.items():
        scope.setdefault(name, []).append(_Subst(value))
    return tuple(state.keys())


# --- Discharge (``dischargeCekValue``, Internal.hs:654-698) ------------------------------

_D_VALUE = 0  # (op, value)
_D_TERM = 1  # (op, term, env, shift)
_D_LAM = 2  # (op, name)
_D_DELAY = 3
_D_FORCE = 4
_D_APPLY = 5
_D_CONSTR = 6  # (op, tag, n)
_D_CASE = 7  # (op, n)
_D_BUILTIN = 8  # (op, fun, forces, n)


def discharge_value(value) -> AST:
    """``dischargeResultToTerm . dischargeCekValue``: the term a value stands for.

    Every variable a closure's environment binds is replaced by the discharged
    value it is bound to; variables bound inside the term are left alone. A
    constant is returned as is (``DischargeConstant``). Iterative.
    """
    if isinstance(value, Constant):
        return value
    if type(value) is _TermCause:
        return discharge_term(value.term, value.env)
    return _discharge([(_D_VALUE, value)])


def discharge_term(term: TTerm, env=ralist.EMPTY) -> AST:
    """A de Bruijn term back to the named AST, instantiating ``env`` (``goValEnv``)."""
    return _discharge([(_D_TERM, term, env, 0)])


def discharge_ast(term: AST) -> AST:
    """A named term with any legacy closure states substituted (``discharge``)."""
    return discharge_term(compile_term(term, free_names="keep"))


def _discharge(stack: list) -> AST:
    out: list = []
    append = stack.append
    index_one = ralist.index_one
    missing = ralist.MISSING
    while stack:
        task = stack.pop()
        op = task[0]
        if op == _D_VALUE:
            v = task[1]
            if isinstance(v, Constant):
                out.append(v)
            elif isinstance(v, VLamAbs):
                # The index on the binder is meaningless (Internal.hs:664-666).
                append((_D_LAM, v.name))
                append((_D_TERM, v.body, v.env, 1))
            elif isinstance(v, VDelay):
                append((_D_DELAY,))
                append((_D_TERM, v.body, v.env, 0))
            elif isinstance(v, VBuiltin):
                append((_D_BUILTIN, v.fun, v.forces, len(v.args)))
                for a in reversed(v.args):
                    append((_D_VALUE, a))
            elif isinstance(v, VConstr):
                append((_D_CONSTR, v.tag, len(v.fields)))
                for f in reversed(v.fields):
                    append((_D_VALUE, f))
            else:
                raise TypeError(f"not a CEK value: {type(v).__name__}")
        elif op == _D_TERM:
            t, env, shift = task[1], task[2], task[3]
            k = t.k
            if k == K_VAR:
                idx = t.index
                if idx <= shift:
                    out.append(Variable(t.name))
                else:
                    v = index_one(env, idx - shift)
                    if v is missing:
                        out.append(Variable(t.name))
                    else:
                        append((_D_VALUE, v))
            elif k == K_LAM:
                append((_D_LAM, t.name))
                append((_D_TERM, t.body, env, shift + 1))
            elif k == K_APPLY:
                append((_D_APPLY,))
                append((_D_TERM, t.arg, env, shift))
                append((_D_TERM, t.fun, env, shift))
            elif k == K_DELAY:
                append((_D_DELAY,))
                append((_D_TERM, t.body, env, shift))
            elif k == K_FORCE:
                append((_D_FORCE,))
                append((_D_TERM, t.body, env, shift))
            elif k == K_CONST:
                out.append(t.value)
            elif k == K_BUILTIN:
                out.append(BuiltIn(t.fun))
            elif k == K_ERROR:
                out.append(Error())
            elif k == K_CONSTR:
                append((_D_CONSTR, t.tag, len(t.fields)))
                for f in reversed(t.fields):
                    append((_D_TERM, f, env, shift))
            elif k == K_CASE:
                append((_D_CASE, len(t.branches)))
                for b in reversed(t.branches):
                    append((_D_TERM, b, env, shift))
                append((_D_TERM, t.scrutinee, env, shift))
            else:
                raise TypeError(f"not a term: {type(t).__name__}")
        elif op == _D_LAM:
            out.append(Lambda(task[1], out.pop()))
        elif op == _D_DELAY:
            out.append(Delay(out.pop()))
        elif op == _D_FORCE:
            out.append(Force(out.pop()))
        elif op == _D_APPLY:
            x = out.pop()
            out.append(Apply(out.pop(), x))
        elif op == _D_CONSTR:
            n = task[2]
            fields = out[len(out) - n :] if n else []
            del out[len(out) - n :]
            out.append(Constr(task[1], fields))
        elif op == _D_CASE:
            n = task[1]
            branches = out[len(out) - n :] if n else []
            del out[len(out) - n :]
            out.append(Case(out.pop(), branches))
        elif op == _D_BUILTIN:
            n = task[3]
            args = out[len(out) - n :] if n else []
            del out[len(out) - n :]
            if task[2] or args:
                out.append(ForcedBuiltIn(task[1], task[2], args))
            else:
                out.append(BuiltIn(task[1]))
    (result,) = out
    return result


# --- Builtin failures --------------------------------------------------------------------

#: The exceptions a builtin denotation signals ``BuiltinFailure`` with
#: (``BuiltinEvaluationFailure``: an operational ``CekEvaluationFailure``,
#: Cek/Internal.hs:519-523). Besides uplc's own
#: :class:`~uplc.ast.BuiltinEvaluationFailure` these are the Python errors the
#: denotations and their libraries fail with: ``ZeroDivisionError`` (the
#: integer divisions), ``OverflowError`` (``integerToByteString``),
#: ``ValueError`` (BLS12-381 point decoding and hashing, ``decodeUtf8``,
#: Schnorr sizes, the Value builtins) and ``IndexError`` (``headList``).
#: Measured on the plutus 1.71 conformance corpus under variants A to G. Every
#: other exception a denotation raises (a ``TypeError``, ``AttributeError``,
#: ``RecursionError``, ...) is a bug in uplc and propagates out of
#: :meth:`Machine.eval`: it never becomes a script failure.
_BUILTIN_FAILURES = (BuiltinEvaluationFailure, ArithmeticError, ValueError, IndexError)

#: ``maxBound :: Int``: a ``constr`` tag above it never selects a branch (Internal.hs:932-938).
_INT_MAX = (1 << 63) - 1


class ComputationResult:
    """The outcome of :meth:`Machine.eval` (Haskell's ``CekReport``).

    :attr:`result` is the discharged result term, or the
    :class:`~uplc.evaluation_exception.CekEvaluationException` the evaluation
    failed with (or a :class:`FreeVariableError` for an open named program).
    The result is discharged when first read, as Haskell's ``runCek`` does
    lazily: a ledger caller that only needs success or failure (or, for
    PlutusV3, whether the result is the unit constant: :attr:`value`) never
    pays for it.
    """

    __slots__ = ("_result", "value", "logs", "cost")

    def __init__(self, result=_NO_RESULT, logs=None, cost=None, *, value=_NO_RESULT):
        if result is _NO_RESULT and value is _NO_RESULT:
            raise TypeError("give the result or the machine value")
        self._result = result
        # A failure (an exception) is its own value.
        self.value = result if value is _NO_RESULT else value
        self.logs = logs if logs is not None else []
        self.cost = cost

    @property
    def result(self):
        if self._result is _NO_RESULT:
            self._result = discharge_value(self.value)
        return self._result

    @result.setter
    def result(self, r):
        self._result = r
        self.value = r

    @property
    def failed(self) -> bool:
        return isinstance(self.value, BaseException)

    def __repr__(self) -> str:
        kind = "failure" if self.failed else "success"
        return f"ComputationResult({kind}, cost={self.cost!r}, logs={self.logs!r})"


class Machine:
    """The CEK machine (``UntypedPlutusCore.Evaluation.Machine.Cek.Internal``).

    The budget is spent in restricting mode (``ExBudgetMode.restricting``):
    the per-step costs accumulate and are spent every ``slippage`` steps
    (``defaultSlippage = 200``, Internal.hs:420-421) and at the end; a builtin
    application is spent when it is saturated. Running out is a
    :class:`~uplc.evaluation_exception.CekOutOfExError`.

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
        slippage: int = DEFAULT_SLIPPAGE,
        semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
        builtin_caser: Optional[BuiltinCaser] = None,
        protocol_version: Optional[int] = None,
    ):
        """``protocol_version`` is the major protocol version the ledger runs the
        script in; only ``unavailableCaserBuiltin``'s message quotes it."""
        self.budget = budget
        self.protocol_version = protocol_version
        self.cek_machine_cost_model = cek_machine_cost_model
        self.builtin_cost_model = builtin_cost_model
        self.slippage = slippage
        self.semantics_variant = BuiltinSemanticsVariant(semantics_variant)
        self.builtin_caser = builtin_caser

    # --- budget ---------------------------------------------------------------------
    #
    # Two budgeting modes, as ``UntypedPlutusCore.Evaluation.Machine.Cek.ExBudgetMode``:
    #
    # * ``restricting`` (ExBudgetMode.hs:121-157): the remaining budget starts at
    #   ``budget``; each spend subtracts with ``SatInt`` arithmetic and fails
    #   with ``CekOutOfExError`` as soon as either component is negative. The
    #   spent budget is ``initB `minusExBudget` remaining``.
    # * ``counting`` (ExBudgetMode.hs:47-70): each spend is added with ``SatInt``
    #   arithmetic and nothing fails.
    #
    # An ``ExRestrictingBudget`` is a pair of ``SatInt``s, so a budget whose two
    # components both exceed ``maxBound`` (such as ``1 << 256``) selects
    # counting mode; otherwise each component is narrowed to ``maxBound``.

    def _start_budgeting(self) -> None:
        self._counting = self.budget.cpu > MAX_BOUND and self.budget.memory > MAX_BOUND
        self._init_cpu = from_integer(self.budget.cpu)
        self._init_mem = from_integer(self.budget.memory)
        if self._counting:
            self._cpu, self._mem = 0, 0
        else:
            self._cpu, self._mem = self._init_cpu, self._init_mem

    def _spend(self, cpu: int, mem: int) -> None:
        """``spendBudget``: spend one ``ExBudget`` (ExBudgetMode.hs:47-70, 146-165)."""
        if self._counting:
            self._cpu = from_integer(self._cpu + cpu)
            self._mem = from_integer(self._mem + mem)
            return
        self._cpu = from_integer(self._cpu - cpu)
        self._mem = from_integer(self._mem - mem)
        if self._cpu < 0 or self._mem < 0:
            raise CekOutOfExError(Budget(self._cpu, self._mem))

    def _spent(self) -> Budget:
        if self._counting:
            return Budget(self._cpu, self._mem)
        return Budget(
            from_integer(self._init_cpu - self._cpu),
            from_integer(self._init_mem - self._mem),
        )

    def spend_budget(self, budget: Budget) -> None:
        self._spend(budget.cpu, budget.memory)

    def _spend_accumulated(self, counts: list) -> None:
        """``spendAccumulatedBudget``: each step kind in ``StepKind`` order."""
        costs = self._step_costs
        for kind in range(_NUM_STEP_KINDS):
            n = counts[kind]
            if n:
                cpu, mem = costs[kind]
                counts[kind] = 0
                # ``stimes n (cekStepCost kind)``: SatInt multiplication.
                self._spend(from_integer(n * cpu), from_integer(n * mem))

    @property
    def remaining_budget(self) -> Budget:
        """The remaining budget of restricting mode, as Haskell prints it.

        Counting mode has none: ``Budget(0, 0)``.
        """
        if self._counting:
            return Budget(0, 0)
        return Budget(self._cpu, self._mem)

    # --- evaluation -----------------------------------------------------------------

    def eval(self, program: Program, *, free_names: str = "error") -> ComputationResult:
        """``runCekDeBruijn``: evaluate a program.

        A :class:`~uplc.evaluation_exception.CekEvaluationException` becomes a
        failed result; any other exception is a bug and propagates.
        ``free_names`` is :func:`compile_term`'s: ``"keep"`` evaluates an open
        term (the ledger scope-checks first and lets the machine fail with
        ``OpenTermEvaluatedMachineError`` on what ``checkScope`` does not see).
        """
        try:
            term = compile_term(program.term, free_names=free_names)
        except FreeVariableError as e:
            # ``deBruijnTerm`` fails before the machine starts.
            return ComputationResult(e, [], Budget(0, 0))
        self._start_budgeting()
        self.logs = []
        caser = self.builtin_caser
        if caser is None:
            from .ledger_api.machine_parameters import caser_for
            from .ledger_api.protocol_versions import newest_pv

            caser = caser_for(newest_pv, program.version)
        self._caser = caser
        self._step_costs = tuple(
            (b.cpu, b.memory)
            for b in (
                budget_cost_of_op_on_model(self.cek_machine_cost_model, op, 0)
                for op in _STEP_KIND_OPS
            )
        )
        try:
            # runCekM (Cek/Internal.hs): the startup cost is spent inside the
            # evaluation, so a budget below it is an evaluation failure
            # (``CekOutOfExError`` with the negative remaining budget), not an
            # exception out of eval.
            startup = budget_cost_of_op_on_model(
                self.cek_machine_cost_model, CekOp.Startup, 0
            )
            self._spend(startup.cpu, startup.memory)
            value = self._run(term)
        except CekEvaluationException as e:
            return ComputationResult(e, self.logs, self._spent())
        return ComputationResult(value=value, logs=self.logs, cost=self._spent())

    def _run(self, term: TTerm):
        """``computeCek`` / ``returnCek`` as one loop (Internal.hs:812-1011)."""
        counts = [0] * _NUM_STEP_KINDS
        total = 0
        slippage = self.slippage
        env = ralist.EMPTY
        ctx = None
        cons = ralist.cons
        index_one = ralist.index_one
        missing = ralist.MISSING
        computing = True
        value = None
        while True:
            if computing:
                k = term.k
                if k == K_ERROR:
                    # No step is counted for ``error`` (Internal.hs:874-875).
                    raise CekEvaluationFailure(_TermCause(term, env))
                # stepAndMaybeSpend
                counts[k] += 1
                total += 1
                if total >= slippage:
                    self._spend_accumulated(counts)
                    total = 0
                if k == K_VAR:
                    value = index_one(env, term.index)
                    if value is missing:
                        raise OpenTermEvaluatedMachineError(
                            _TermCause(term, ralist.EMPTY)
                        )
                    computing = False
                elif k == K_APPLY:
                    ctx = FrameAwaitFunTerm(env, term.arg, ctx)
                    term = term.fun
                elif k == K_LAM:
                    value = VLamAbs(term.name, term.body, env)
                    computing = False
                elif k == K_CONST:
                    value = term.value
                    computing = False
                elif k == K_FORCE:
                    ctx = FrameForce(ctx)
                    term = term.body
                elif k == K_DELAY:
                    value = VDelay(term.body, env)
                    computing = False
                elif k == K_BUILTIN:
                    value = VBuiltin(term.fun, 0, ())
                    computing = False
                elif k == K_CONSTR:
                    fields = term.fields
                    if fields:
                        ctx = FrameConstr(env, term.tag, fields, 1, [], ctx)
                        term = fields[0]
                    else:
                        value = VConstr(term.tag, ())
                        computing = False
                else:  # K_CASE
                    ctx = FrameCases(env, term.branches, ctx)
                    term = term.scrutinee
                continue

            # returnCek
            if ctx is None:
                self._spend_accumulated(counts)
                return value
            fk = ctx.k
            if fk == F_AWAIT_FUN_TERM:
                env = ctx.env
                term = ctx.arg
                ctx = FrameAwaitArg(value, ctx.ctx)
                computing = True
            elif fk == F_AWAIT_ARG:
                fun = ctx.fun
                ctx = ctx.ctx
                # applyEvaluate
                if type(fun) is VLamAbs:
                    env = cons(value, fun.env)
                    term = fun.body
                    computing = True
                else:
                    value = self._apply_builtin(fun, value)
            elif fk == F_AWAIT_FUN_VALUE:
                arg = ctx.arg
                ctx = ctx.ctx
                if type(value) is VLamAbs:
                    env = cons(arg, value.env)
                    term = value.body
                    computing = True
                else:
                    value = self._apply_builtin(value, arg)
            elif fk == F_FORCE:
                ctx = ctx.ctx
                # forceEvaluate
                if type(value) is VDelay:
                    env = value.env
                    term = value.body
                    computing = True
                else:
                    value = self._force_builtin(value)
            elif fk == F_CONSTR:
                done = ctx.done
                done.append(value)
                todo = ctx.todo
                i = ctx.next
                if i < len(todo):
                    env = ctx.env
                    term = todo[i]
                    ctx = FrameConstr(env, ctx.tag, todo, i + 1, done, ctx.ctx)
                    computing = True
                else:
                    value = VConstr(ctx.tag, tuple(done))
                    ctx = ctx.ctx
            else:  # F_CASES
                env = ctx.env
                branches = ctx.branches
                ctx = ctx.ctx
                term, fields = self._select_branch(value, branches)
                if fields:
                    ctx = _push_args(fields, ctx)
                computing = True

    def _select_branch(self, value, branches: tuple):
        """``returnCek (FrameCases ..)`` (Internal.hs:931-950): the branch and its arguments."""
        if type(value) is VConstr:
            tag = value.tag
            if tag > _INT_MAX or tag >= len(branches):
                raise MissingCaseBranchMachineError(tag, value)
            return branches[tag], value.fields
        if isinstance(value, Constant):
            r = self._case_builtin(value, len(branches))
            if isinstance(r, str):
                raise CekCaseBuiltinError(r, value)
            index, fields = r
            return branches[index], fields
        raise NonConstrScrutinizedMachineError(value)

    def _case_builtin(self, c: Constant, n: int):
        """``unCaserBuiltin``: ``caseBuiltinDefault`` (PlutusCore/Default/Universe.hs:982-1048).

        The branch index and the spine of constants it is applied to, or the
        ``HeadError`` text.
        """
        caser = self._caser
        if caser == BuiltinCaser.UNAVAILABLE:
            # unavailableCaserBuiltin (PlutusCore/Builtin/Case.hs:63-67)
            pv = self.protocol_version
            return (
                "'case' on values of built-in types is not supported in protocol version "
                + (str(pv) if pv is not None else "<unknown>")
            )
        if isinstance(c, BuiltinUnit):
            return (0, ()) if n == 1 else _out_of_bounds(c, n)
        if isinstance(c, BuiltinBool):
            if not c.value and n in (1, 2):
                return (0, ())
            if c.value and n == 2:
                return (1, ())
            return _out_of_bounds(c, n)
        if isinstance(c, BuiltinInteger):
            if 0 <= c.value < n:
                return (c.value, ())
            return _out_of_bounds(c, n)
        if isinstance(c, PlutusData):
            if caser != BuiltinCaser.FULL:
                # caseBuiltinNoData (Universe.hs:1027-1033)
                return "Casing on data is not supported"
            # caseBuiltinData (Universe.hs:1035-1048)
            if not isinstance(c, PlutusConstr):
                return "Casing on data only supports Data.Constr values"
            if 0 <= c.constructor < n:
                return (c.constructor, (BuiltinList(list(c.fields), PlutusData()),))
            return _out_of_bounds(c, n)
        if isinstance(c, BuiltinList):
            if n == 1 or n == 2:
                if c.values:
                    return (0, (c.values[0], c[1:]))
                if n == 2:
                    return (1, ())
                return "Expected non-empty list, got empty list for casing list"
            return _out_of_bounds(c, n)
        if isinstance(c, BuiltinPair):
            if n == 1:
                return (0, (c.l_value, c.r_value))
            return _out_of_bounds(c, n)
        return f"{c.typestring()} isn't supported in 'case'"

    def _force_builtin(self, value):
        """``forceEvaluate`` on a value that is not a ``delay`` (Internal.hs:962-977)."""
        if type(value) is VBuiltin:
            if value.forces < BuiltInFunForceMap[value.fun] and not value.args:
                return VBuiltin(value.fun, value.forces + 1, value.args)
            raise BuiltinTermArgumentExpectedMachineError(ForcedCause(value))
        raise NonPolymorphicInstantiationMachineError(value)

    def _apply_builtin(self, fun, arg):
        """``applyEvaluate`` on a value that is not a lambda (Internal.hs:991-1008)."""
        if type(fun) is not VBuiltin:
            raise NonFunctionalApplicationMachineError(fun)
        builtin = fun.fun
        if fun.forces != BuiltInFunForceMap[builtin]:
            # The builtin expects a force next.
            raise UnexpectedBuiltinTermArgumentMachineError(
                VBuiltin(builtin, fun.forces, fun.args + (arg,))
            )
        eval_fun = BuiltInFunEvalMap.get(builtin)
        if eval_fun is None:
            # Decodable and parseable, but uplc has no denotation for it: a bug,
            # never a script failure.
            raise NotImplementedError(
                f"builtin {builtin.name} is not implemented in uplc"
            )
        args = fun.args + (arg,)
        if eval_fun.__code__.co_argcount != len(args):
            return VBuiltin(builtin, fun.forces, args)
        return self._eval_builtin_app(builtin, eval_fun, args)

    def _eval_builtin_app(self, builtin: BuiltInFun, eval_fun, args: tuple):
        """``evalBuiltinApp`` of a saturated application (Internal.hs:1058-1076)."""
        variant = self.semantics_variant
        arguments = list(args)
        # Every argument is unlifted, left to right, before the application is
        # costed (deferred unlifting, PlutusCore/Builtin/Meaning.hs:231-260): an
        # argument of the wrong type is a structural unlifting error, one out
        # of the bounds of its Haskell type an operational one
        # (``builtinErrorToEvaluationError``, Cek/Internal.hs:519-523).
        try:
            wrong_data_constructor = unlift_arguments(
                builtin, eval_fun, arguments, variant
            )
        except BuiltinTypeError as e:
            raise UnliftingMachineError(
                str(e), VBuiltin(builtin, BuiltInFunForceMap[builtin], args)
            ) from None
        except UnliftingError as e:
            raise CekEvaluationFailure(
                VBuiltin(builtin, BuiltInFunForceMap[builtin], args), str(e)
            ) from None
        # Spend the ``ExBudgetStream`` of the application element by element
        # (``spendBudgetStream``, Cek/Internal.hs:1058-1076): the CPU and memory
        # costing functions run on the shared, lazily computed ``memoryUsage``
        # streams of the arguments and their streams are zipped
        # (``runCostingFunNArguments``, CostingFun/Core.hs). Running out part
        # way through is a ``CekOutOfExError`` at that element.
        spend = self._spend
        for cpu, mem in builtin_budget_stream(
            self.builtin_cost_model, builtin, arguments, variant
        ):
            spend(cpu, mem)
        if wrong_data_constructor:
            raise CekEvaluationFailure(
                VBuiltin(builtin, BuiltInFunForceMap[builtin], args),
                f"{builtin.name}: unexpected Data constructor",
            )
        denotation = variant_denotation(builtin, variant) or eval_fun
        try:
            check_after_costing(builtin, arguments, variant)
            res = denotation(*arguments)
        except BuiltinTypeError as e:
            # A structural unlifting error: an argument of the wrong type or a
            # non-constant (``typeMismatchError``, ``notAConstant``).
            raise UnliftingMachineError(
                str(e), VBuiltin(builtin, BuiltInFunForceMap[builtin], args)
            ) from None
        except UnliftingError as e:
            raise CekEvaluationFailure(
                VBuiltin(builtin, BuiltInFunForceMap[builtin], args), str(e)
            ) from None
        except _BUILTIN_FAILURES as e:
            raise CekEvaluationFailure(
                VBuiltin(builtin, BuiltInFunForceMap[builtin], args),
                f"{type(e).__name__}: {e}",
            ) from None
        if builtin == BuiltInFun.Trace:
            # ``trace`` emits its message (BuiltinSuccessWithLogs).
            self.logs.append(arguments[0].value)
        return res


def _out_of_bounds(c: Constant, n: int) -> str:
    """``outOfBoundsErr`` (PlutusCore/Default/Universe.hs:944-951).

    ``display x`` of the scrutinee: ``render (prettyConst juxtRenderContext x)``
    (``instance Pretty (Some (ValueOf uni))``, PlutusCore/Pretty/PrettyConst.hs:194-195).
    """
    from .pretty.doc import render
    from .pretty.readable import JUXT_ARG_CONTEXT, pretty_constant

    shown = render(pretty_constant(c, JUXT_ARG_CONTEXT))
    return f"'case {shown}' is out of bounds for the given number of branches: {n}"


class _TermCause:
    """The cause of an error raised on a term (not a value): discharged on demand."""

    __slots__ = ("term", "env")

    def __init__(self, term: TTerm, env):
        self.term = term
        self.env = env
