"""Typed CEK evaluation errors.

Haskell (plutus-core 1.71.0.0):

* ``PlutusCore.Evaluation.Error.EvaluationError structural operational``
  (plutus-core/src/PlutusCore/Evaluation/Error.hs:43-45): an error is either
  *structural* (``StructuralError``: the program is ill-formed for the
  machine, e.g. applying a non-function) or *operational*
  (``OperationalError``: the program itself went wrong, e.g. ``error`` or a
  failing builtin);
* ``PlutusCore.Evaluation.Machine.Exception.MachineError``
  (Exception.hs:39-60): the structural errors of the machines;
* ``UntypedPlutusCore.Evaluation.Machine.Cek.Internal.CekUserError``
  (Cek/Internal.hs:497-504): the operational errors of the CEK machine;
* ``CekEvaluationException`` (Cek/Internal.hs:516-517): ``ErrorWithCause``
  of the two, with the discharged term that caused it.

Only these exceptions are evaluation failures. :meth:`uplc.machine.Machine.eval`
turns exactly them into a failed :class:`~uplc.machine.ComputationResult`; any
other Python exception raised while evaluating is a bug in uplc and
propagates to the caller. A script must never "fail" because of a Python
error the Haskell machine has no counterpart for.

``PanicMachineError`` (Haskell's wrapper for a GHC exception caught during
evaluation) has no counterpart here on purpose: such an exception is not
turned into a script failure but raised.

The cause of an error is kept as the CEK value or term the machine held and
is only discharged into a term when :attr:`CekEvaluationException.cause` is
read, as Haskell builds it lazily (``throwErrorDischarged``,
Cek/Internal.hs:555-560).
"""

from __future__ import annotations

from typing import Any, Optional

__all__ = [
    "CekEvaluationException",
    "StructuralError",
    "OperationalError",
    "MachineError",
    "NonPolymorphicInstantiationMachineError",
    "NonFunctionalApplicationMachineError",
    "OpenTermEvaluatedMachineError",
    "UnliftingMachineError",
    "BuiltinTermArgumentExpectedMachineError",
    "UnexpectedBuiltinTermArgumentMachineError",
    "NonConstrScrutinizedMachineError",
    "MissingCaseBranchMachineError",
    "CekUserError",
    "CekCaseBuiltinError",
    "CekOutOfExError",
    "CekEvaluationFailure",
]

_NO_CAUSE = object()


class CekEvaluationException(RuntimeError):
    """``CekEvaluationException``: an evaluation failure of the CEK machine.

    Subclasses :class:`RuntimeError` so existing callers that test for it keep
    working. Use :attr:`is_structural` / :attr:`is_operational` (Haskell's
    ``splitStructuralOperational``) to tell the two kinds apart.
    """

    is_structural: bool = False

    def __init__(self, message: str, cause: Any = None):
        super().__init__(message)
        self._cause_raw = cause
        self._cause = _NO_CAUSE

    @property
    def is_operational(self) -> bool:
        return not self.is_structural

    @property
    def cause(self):
        """The discharged term that caused the error (``ErrorWithCause``'s cause), or ``None``."""
        if self._cause is _NO_CAUSE:
            raw = self._cause_raw
            if raw is None:
                self._cause = None
            else:
                from .machine import discharge_value

                if type(raw) is ForcedCause:
                    from .ast import Force

                    self._cause = Force(discharge_value(raw.value))
                else:
                    self._cause = discharge_value(raw)
        return self._cause

    def __reduce__(self):
        # The cause can hold machine values, which need not pickle; keep the
        # message and the error's own fields (multiprocessing callers).
        state = {k: v for k, v in self.__dict__.items() if not k.startswith("_cause")}
        return (_rebuild, (type(self), self.args, state))


def _rebuild(cls, args, state):
    err = cls.__new__(cls)
    RuntimeError.__init__(err, *args)
    err.__dict__.update(state)
    err._cause_raw = None
    err._cause = None
    return err


class ForcedCause:
    """The cause ``Force () (dischargeCekValue value)``, discharged only when it is read.

    Forcing a builtin that expects a term argument fails with the forced term
    as the cause: ``let term' = Force () term`` (Cek/Internal.hs:962-975).
    """

    __slots__ = ("value",)

    def __init__(self, value: Any):
        self.value = value


class StructuralError(CekEvaluationException):
    """``StructuralError (MachineError fun)``."""

    is_structural = True


class OperationalError(CekEvaluationException):
    """``OperationalError CekUserError``."""

    is_structural = False


# --- MachineError (PlutusCore.Evaluation.Machine.Exception, Exception.hs:39-60) ---
# The messages are the ``PrettyBy config (MachineError fun)`` texts (Exception.hs:99-127).


class MachineError(StructuralError):
    """``MachineError fun``: the structural errors of the CEK machine."""

    message = ""

    def __init__(self, cause: Any = None, message: Optional[str] = None):
        super().__init__(message if message is not None else self.message, cause)


class NonPolymorphicInstantiationMachineError(MachineError):
    """Forcing a value that is neither a ``delay`` nor a builtin expecting a force."""

    message = "Attempted to instantiate a non-polymorphic term."


class NonFunctionalApplicationMachineError(MachineError):
    """Applying a value that is neither a lambda nor a builtin."""

    message = "Attempted to apply a non-function."


class OpenTermEvaluatedMachineError(MachineError):
    """Looking up a variable the environment does not bind (``lookupVarName``)."""

    message = "Cannot evaluate an open term"


class UnliftingMachineError(MachineError):
    """``UnliftingMachineError``: a structural unlifting error of a builtin argument.

    Haskell: ``builtinErrorToEvaluationError`` maps a *structural* unlifting
    error (a type mismatch, or a non-constant where a constant is expected:
    ``typeMismatchError``, ``notAConstant``) here; an *operational* one (a
    value out of the bounds of the Haskell type) becomes
    :class:`CekEvaluationFailure` (Cek/Internal.hs:519-523).
    """

    def __init__(self, unlifting_message: str, cause: Any = None):
        self.unlifting_message = unlifting_message
        super().__init__(cause, unlifting_message)


class BuiltinTermArgumentExpectedMachineError(MachineError):
    """Forcing a builtin application that expects a term argument (``forceEvaluate``)."""

    message = "A builtin expected a term argument, but something else was received"


class UnexpectedBuiltinTermArgumentMachineError(MachineError):
    """Applying a builtin that expects a force to a term argument (``applyEvaluate``)."""

    message = "A builtin received a term argument when something else was expected"


class NonConstrScrutinizedMachineError(MachineError):
    """``case`` on a value that is neither a ``constr`` nor a constant."""

    message = "A non-constructor/non-builtin value was scrutinized in a case expression"


class MissingCaseBranchMachineError(MachineError):
    """``case`` on ``constr i`` with no branch ``i``."""

    def __init__(self, index: int, cause: Any = None):
        self.index = index
        super().__init__(
            cause,
            f"Case expression missing the branch required by the scrutinee tag: {index}",
        )


# --- CekUserError (Cek/Internal.hs:497-504; Pretty at :614-625) ---


class CekUserError(OperationalError):
    """``CekUserError``: the operational errors of the CEK machine."""


class CekCaseBuiltinError(CekUserError):
    """``CekCaseBuiltinError``: ``case`` over a value of a built-in type failed."""

    def __init__(self, text: str, cause: Any = None):
        self.text = text
        super().__init__(
            f"'case' over a value of a built-in type failed with\n{text}", cause
        )


class CekOutOfExError(CekUserError):
    """``CekOutOfExError``: the budget ran out (restricting mode).

    :attr:`remaining` is the final, overspent (negative) budget
    (``ExRestrictingBudget``).
    """

    def __init__(self, remaining):
        self.remaining = remaining
        super().__init__(
            "The machine terminated part way through evaluation due to "
            "overspending the budget. The budget when the machine terminated "
            f"was: {{ cpu: {remaining.cpu} | mem: {remaining.memory} }} "
            "Negative numbers indicate the overspent budget; note that this only "
            "indicates the budget that was needed for the next step, not to run "
            "the program to completion."
        )


class CekEvaluationFailure(CekUserError):
    """``CekEvaluationFailure``: ``error`` was evaluated or a builtin application failed."""

    def __init__(self, cause: Any = None, detail: Optional[str] = None):
        self.detail = detail
        super().__init__(
            "The machine terminated because of an error, either from a built-in "
            "function or from an explicit use of 'error'."
            + (f" ({detail})" if detail else ""),
            cause,
        )
