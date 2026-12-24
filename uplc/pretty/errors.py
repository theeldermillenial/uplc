"""``show`` of a ``CekEvaluationException``, as plutus-core 1.71.0.0 renders it.

Haskell:

* ``instance Show (ErrorWithCause err cause)``: ``show = render . prettyPlcReadable``
  (PlutusCore/Evaluation/ErrorWithCause.hs), with the ``PrettyBy`` instance

  .. code-block:: haskell

      prettyBy config (ErrorWithCause err mayCause) =
        fold [ "An error has occurred:", hardline, prettyBy config err
             , case mayCause of
                 Nothing -> mempty
                 Just cause -> hardline <> "Caused by:" <+> prettyBy config cause ]

* ``PrettyBy config (EvaluationError structural operational)``
  (PlutusCore/Evaluation/Error.hs): the structural error by ``PrettyBy``, the
  operational one by ``Pretty``;
* ``PrettyBy config (MachineError fun)`` (PlutusCore/Evaluation/Machine/Exception.hs:99-127);
* ``Pretty UnliftingError`` (PlutusCore/Builtin/Result.hs:92-98);
* ``Pretty CekUserError`` (UntypedPlutusCore/Evaluation/Machine/Cek/Internal.hs:614-627)
  and ``Pretty ExBudget`` (PlutusCore/Evaluation/Machine/ExBudget.hs:209-215).

The ledger's ``PlutusFailure`` text carries this through ``show`` of
``EvaluationError``'s ``CekError`` (:mod:`uplc.ledger_api.eval`).
"""

from __future__ import annotations

from ..evaluation_exception import (
    CekCaseBuiltinError,
    CekEvaluationException,
    CekEvaluationFailure,
    CekOutOfExError,
    MachineError,
    MissingCaseBranchMachineError,
    UnliftingMachineError,
)
from .doc import Doc, braces, cat, hardline, parens, space_cat, text, vcat, vsep, render
from .readable import NAMED_DEBRUIJN, pretty_term

__all__ = ["cek_exception_doc", "show_cek_exception", "evaluation_error_doc"]

_EVALUATION_FAILURE = (
    "The machine terminated because of an error, either from a built-in function "
    "or from an explicit use of 'error'."
)


def _ex_budget_doc(cpu: int, mem: int) -> Doc:
    """``pretty (ExBudget cpu memory) = parens $ braces $ vsep ["cpu:" <+> cpu, "| mem:" <+> mem]``."""
    return parens(
        braces(
            vsep(
                [
                    space_cat(text("cpu:"), text(str(cpu))),
                    space_cat(text("| mem:"), text(str(mem))),
                ]
            )
        )
    )


def evaluation_error_doc(e: CekEvaluationException) -> Doc:
    """``prettyBy config`` of the ``EvaluationError (MachineError fun) CekUserError`` part."""
    if isinstance(e, UnliftingMachineError):
        return text("Could not unlift a value:") + hardline + text(e.unlifting_message)
    if isinstance(e, MissingCaseBranchMachineError):
        return space_cat(
            text("Case expression missing the branch required by the scrutinee tag:"),
            text(str(e.index)),
        )
    if isinstance(e, MachineError):
        return text(type(e).message)
    if isinstance(e, CekCaseBuiltinError):
        return vcat(
            [text("'case' over a value of a built-in type failed with"), text(e.text)]
        )
    if isinstance(e, CekOutOfExError):
        r = e.remaining
        return cat(
            [
                text(
                    "The machine terminated part way through evaluation due to "
                    "overspending the budget."
                ),
                text("The budget when the machine terminated was:"),
                _ex_budget_doc(r.cpu, r.memory),
                text(
                    "Negative numbers indicate the overspent budget; note that this "
                    "only indicates the budget that was needed for the next step, not "
                    "to run the program to completion."
                ),
            ]
        )
    if isinstance(e, CekEvaluationFailure):
        return text(_EVALUATION_FAILURE)
    raise TypeError(f"not a CEK evaluation error: {type(e).__name__}")


def cek_exception_doc(e: CekEvaluationException, names=None) -> Doc:
    """``prettyBy (prettyConfigPlcReadable ...) (ErrorWithCause err mayCause)``."""
    doc = text("An error has occurred:") + hardline + evaluation_error_doc(e)
    cause = e.cause
    if cause is not None:
        doc = (
            doc
            + hardline
            + space_cat(text("Caused by:"), pretty_term(cause, names or NAMED_DEBRUIJN))
        )
    return doc


def show_cek_exception(e: CekEvaluationException, names=None) -> str:
    """``show`` of the exception: ``render . prettyPlcReadable``."""
    return render(cek_exception_doc(e, names))
