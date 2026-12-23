"""Script evaluation for the ledger, as plutus-ledger-api 1.71.0.0 has it.

Haskell: ``PlutusLedgerApi.Common.Eval`` and ``UntypedPlutusCore.Check.Scope``.

* :class:`EvaluationError` (``CekError``, ``DeBruijnError``, ``CodecError``,
  ``CostModelParameterMismatch``, ``InvalidReturnValue``) with the derived
  ``Show`` the ledger quotes: ``explainPlutusEvaluationError`` puts
  ``"The plutus evaluation error is: " ++ show e`` into the ``PlutusFailure``
  (cardano-ledger-core ``Cardano.Ledger.Plutus.Evaluate``);
* :class:`VerboseMode` and the log output;
* :func:`mk_term_to_evaluate` (``mkTermToEvaluate``): apply the ``Data``
  arguments, check the Plutus Core version is available in (language,
  protocol version) and scope-check (:func:`check_scope`);
* :func:`to_machine_parameters` (``toMachineParameters``) and
  :func:`evaluate_term` (``evaluateTerm``);
* :func:`evaluate_script_restricting` / :func:`evaluate_script_counting`,
  returning ``(LogOutput, Either EvaluationError ExBudget)`` as the pair
  ``(logs, result)`` where ``result`` is a :class:`~uplc.cost_model.Budget`
  or an :class:`EvaluationError`;
* :func:`process_logs_and_errors` (``processLogsAndErrors``): from PlutusV3
  on a script must return ``()``.
"""

from __future__ import annotations

import enum
import re
from typing import List, Sequence, Tuple, Union

from ..ast import (
    AST,
    Apply,
    BoundStateDelay,
    BoundStateLambda,
    BuiltinUnit,
    Force,
    PlutusData,
    Program,
    Variable,
)
from ..cost_model import Budget
from ..evaluation_exception import CekEvaluationException
from ..pretty.hshow import con
from .evaluation_context import EvaluationContext
from .serialised_script import (
    PlutusCoreLanguageNotAvailableError,
    ScriptDecodeError,
    ScriptForEvaluation,
)
from .versions import PlutusLedgerLanguage, plc_versions_available_in

__all__ = [
    "CekError",
    "CodecError",
    "CostModelParameterMismatch",
    "DeBruijnError",
    "EvaluationError",
    "FreeIndex",
    "InvalidReturnValue",
    "VerboseMode",
    "check_scope",
    "evaluate_script_counting",
    "evaluate_script_restricting",
    "evaluate_term",
    "mk_term_to_evaluate",
    "process_logs_and_errors",
    "to_machine_parameters",
]

#: ``maxBound :: SatInt``; a budget above it in both components is counting mode.
_MAX_BOUND = 2**63 - 1
_COUNTING = Budget(_MAX_BOUND + 1, _MAX_BOUND + 1)


class VerboseMode(enum.Enum):
    """``VerboseMode``: ``Verbose`` accumulates the traces, ``Quiet`` nothing."""

    Verbose = "Verbose"
    Quiet = "Quiet"


# --- PlutusCore.DeBruijn.FreeVariableError ----------------------------------------------


class FreeIndex:
    """``FreeIndex !Index`` (``FreeVariableError``); ``Index`` shows as its ``Word64``."""

    __slots__ = ("index",)

    def __init__(self, index: int):
        self.index = index

    def show(self, d: int = 0) -> str:
        return con("FreeIndex", [str(self.index)], d)

    def pretty(self) -> str:
        return f"Free index: {self.index}"

    def __eq__(self, other) -> bool:
        return type(other) is FreeIndex and other.index == self.index

    def __hash__(self) -> int:
        return hash(("FreeIndex", self.index))

    def __repr__(self) -> str:
        return self.show()


# --- EvaluationError -------------------------------------------------------------------


class EvaluationError(Exception):
    """``EvaluationError`` (derived ``Show``, ``Eq``).

    ``str()`` and :meth:`show` are the derived ``Show`` (what the ledger
    prints); :meth:`pretty` is the ``Pretty`` instance.
    """

    def show(self, d: int = 0) -> str:
        return type(self).__name__

    def pretty(self) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def __str__(self) -> str:
        return self.show()

    def __eq__(self, other) -> bool:
        return type(self) is type(other) and self.args == other.args

    def __hash__(self) -> int:
        return hash((type(self), self.args))


class CekError(EvaluationError):
    """``CekError !(CekEvaluationException NamedDeBruijn DefaultUni DefaultFun)``.

    The exception's ``Show`` is ``render . prettyPlcReadable`` and defines only
    ``show``, so it is not parenthesised: ``CekError An error has occurred:...``.
    """

    def __init__(self, exception: CekEvaluationException):
        self.exception = exception
        super().__init__(exception)

    def show(self, d: int = 0) -> str:
        from ..pretty.errors import show_cek_exception

        s = "CekError " + show_cek_exception(self.exception)
        return f"({s})" if d >= 11 else s

    def pretty(self) -> str:
        """``prettyClassic e``: uplc renders the readable view (see the gaps page)."""
        from ..pretty.errors import show_cek_exception

        return show_cek_exception(self.exception)


class DeBruijnError(EvaluationError):
    """``DeBruijnError !FreeVariableError``: ``checkScope`` found a free variable."""

    def __init__(self, error: FreeIndex):
        self.error = error
        super().__init__(error)

    def show(self, d: int = 0) -> str:
        return con("DeBruijnError", [self.error.show(11)], d)

    def pretty(self) -> str:
        return self.error.pretty()


class CodecError(EvaluationError):
    """``CodecError !ScriptDecodeError``."""

    def __init__(self, error: ScriptDecodeError):
        self.error = error
        super().__init__(error)

    def show(self, d: int = 0) -> str:
        return con("CodecError", [self.error.show(11)], d)

    def pretty(self) -> str:
        return str(self.error)


class CostModelParameterMismatch(EvaluationError):
    """``CostModelParameterMismatch``."""

    def pretty(self) -> str:
        return "Cost model parameters were not as we expected"


class InvalidReturnValue(EvaluationError):
    """``InvalidReturnValue``: a PlutusV3+ script returned something other than ``()``."""

    def pretty(self) -> str:
        return (
            "The evaluation finished but the result value is not valid. "
            "Plutus V3 scripts must return BuiltinUnit. "
            "Returning any other value is considered a failure."
        )


# --- checkScope ------------------------------------------------------------------------

_FREE = re.compile(r"free_(\d+)\Z")


def check_scope(term: AST) -> None:
    """``checkScope`` (UntypedPlutusCore/Check/Scope.hs): raise :class:`DeBruijnError`.

    Descends only into ``Var``, ``LamAbs``, ``Apply``, ``Force`` and ``Delay``,
    left to right; a variable whose index is not in ``1..lvl`` is
    ``FreeIndex i``. ``constr`` fields and ``case`` branches are not checked:
    a free variable there fails in the machine
    (``OpenTermEvaluatedMachineError``) if it is reached. uplc's decoded
    programs name the variables no lambda binds ``free_<index>``; a binder's
    index is always 0 after flat decoding, which the check also demands.
    """
    bound: dict = {}
    # Frames: a term, or ("leave", name).
    stack: list = [term]
    while stack:
        t = stack.pop()
        if type(t) is tuple:
            name = t[1]
            bound[name] -= 1
            continue
        if isinstance(t, Variable):
            if bound.get(t.name):
                continue
            m = _FREE.match(t.name)
            raise DeBruijnError(FreeIndex(int(m.group(1)) if m else 0))
        if isinstance(t, BoundStateLambda):
            bound[t.var_name] = bound.get(t.var_name, 0) + 1
            stack.append(("leave", t.var_name))
            stack.append(t.term)
        elif isinstance(t, Apply):
            stack.append(t.x)
            stack.append(t.f)
        elif isinstance(t, (Force, BoundStateDelay)):
            stack.append(t.term)


# --- mkTermToEvaluate / toMachineParameters / evaluateTerm -----------------------------


def mk_term_to_evaluate(
    ledger_language,
    protocol_version: int,
    script: ScriptForEvaluation,
    args: Sequence[PlutusData],
) -> Program:
    """``mkTermToEvaluate ll pv script args``: the applied program, or :class:`EvaluationError`.

    1. ``appliedT = mkIterAppNoAnn t (mkConstant () <$> args)``;
    2. the program's version must be in ``plcVersionsAvailableIn ll pv``,
       else ``CodecError (PlutusCoreLanguageNotAvailableError v ll pv)``;
    3. :func:`check_scope` of ``appliedT`` (``DeBruijnError``).
    """
    ll = PlutusLedgerLanguage(ledger_language)
    program = script.program
    term = program.term
    for a in args:
        term = Apply(term, a)
    v = tuple(program.version)
    if v not in set(map(tuple, plc_versions_available_in(ll, protocol_version))):
        raise CodecError(PlutusCoreLanguageNotAvailableError(v, ll, protocol_version))
    check_scope(term)
    return Program(v, term)


def to_machine_parameters(protocol_version: int, plc_version, ectx: EvaluationContext):
    """``toMachineParameters pv plcVersion ectx``: ``(caser, machine variant parameters)``.

    The bundle is ``lookup (toSemVar pv) machParsCache``; a miss is Haskell's
    ``error "Internal error: <ll> does not support protocol version <pv>"``,
    raised here as a ``RuntimeError`` (it is not an evaluation failure).
    """
    pars = ectx.lookup(ectx.to_sem_var(protocol_version))
    if pars is None:
        raise RuntimeError(
            f"Internal error: {ectx.ledger_language.name} does not support "
            f"protocol version {protocol_version}"
        )
    return ectx.caser_builtin(protocol_version, tuple(plc_version)), pars


def evaluate_term(
    budget: Budget,
    protocol_version: int,
    plc_version,
    verbose: VerboseMode,
    ectx: EvaluationContext,
    program: Program,
):
    """``evaluateTerm budgetMode pv plcVersion verbose ectx term`` (``runCekDeBruijn``).

    ``budget`` above ``maxBound`` in both components is counting mode, else
    restricting. Returns the :class:`~uplc.machine.ComputationResult`; with
    :attr:`VerboseMode.Quiet` its logs are empty (``noEmitter``).
    """
    from ..machine import Machine

    caser, pars = to_machine_parameters(protocol_version, plc_version, ectx)
    machine = Machine(
        budget,
        pars.cek_machine_cost_model,
        pars.builtin_cost_model,
        semantics_variant=pars.semantics_variant,
        builtin_caser=caser,
        protocol_version=protocol_version,
    )
    res = machine.eval(program, free_names="keep")
    if verbose is not VerboseMode.Verbose:
        res.logs = []
    return res


def process_logs_and_errors(ledger_language, res) -> None:
    """``processLogsAndErrors ll logs res``: the result's verdict (logs are kept by the caller).

    A failure is ``CekError``; ``()`` is a success for every language; any
    other result is a success only for PlutusV1 and PlutusV2, else
    ``InvalidReturnValue``.
    """
    value = res.value
    if isinstance(value, CekEvaluationException):
        raise CekError(value)
    if isinstance(value, BaseException):  # pragma: no cover - a bug, not a failure
        raise value
    if isinstance(value, BuiltinUnit):
        return
    if PlutusLedgerLanguage(ledger_language) not in (
        PlutusLedgerLanguage.PlutusV1,
        PlutusLedgerLanguage.PlutusV2,
    ):
        raise InvalidReturnValue()


Result = Union[Budget, EvaluationError]


def _evaluate(ll, pv, verbose, ectx, budget, script, args) -> Tuple[List[str], Result]:
    try:
        applied = mk_term_to_evaluate(ll, pv, script, args)
    except EvaluationError as e:
        # ``runExceptT`` stops before anything is told: no logs.
        return [], e
    res = evaluate_term(budget, pv, applied.version, verbose, ectx, applied)
    logs = list(res.logs)
    try:
        process_logs_and_errors(ll, res)
    except EvaluationError as e:
        return logs, e
    return logs, res.cost


def evaluate_script_restricting(
    ledger_language,
    protocol_version: int,
    verbose: VerboseMode,
    ectx: EvaluationContext,
    budget: Budget,
    script: ScriptForEvaluation,
    args: Sequence[PlutusData],
) -> Tuple[List[str], Result]:
    """``evaluateScriptRestricting ll pv verbose ectx budget p args``.

    Returns ``(logs, budget - final)`` on success and ``(logs, error)`` on
    failure; the logs of a failed evaluation are kept (``tell logs`` runs
    before the verdict).
    """
    return _evaluate(
        ledger_language, protocol_version, verbose, ectx, budget, script, args
    )


def evaluate_script_counting(
    ledger_language,
    protocol_version: int,
    verbose: VerboseMode,
    ectx: EvaluationContext,
    script: ScriptForEvaluation,
    args: Sequence[PlutusData],
) -> Tuple[List[str], Result]:
    """``evaluateScriptCounting ll pv verbose ectx p args``: the budget the script needs."""
    return _evaluate(
        ledger_language, protocol_version, verbose, ectx, _COUNTING, script, args
    )
