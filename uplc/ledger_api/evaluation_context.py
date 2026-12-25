"""The ledger's evaluation contexts, as plutus-ledger-api 1.71.0.0 builds them.

Haskell:

* ``EvaluationContext`` and ``mkDynEvaluationContext``
  (``PlutusLedgerApi/Common/Eval.hs``);
* ``mkEvaluationContext`` of ``PlutusLedgerApi.V1/V2/V3/V4.EvaluationContext``:
  ``tagWithParamNames >=> pure . toCostModelParams >=> mkDynEvaluationContext
  ll defaultCaserBuiltinFor semVars toSemVar``;
* ``mkMachineVariantParametersFor`` (``PlutusCore/Evaluation/Machine/
  MachineParameters/Default.hs:66-78``): one machine-parameter bundle per
  semantics variant of the language, each ``applyCostModelParams
  (cekCostModelForVariant semVar) params``.

The cost model is applied once per variant when the context is made, as the
ledger does on every protocol update; evaluation then looks the bundle up by
``toSemVar pv`` (:func:`uplc.ledger_api.eval.to_machine_parameters`).

======================  =====================  ============================
language                variants (cache)       ``toSemVar pv``
======================  =====================  ============================
PlutusV1, PlutusV2      A, B, D, F             <Chang A; <vR B; <Dij. D; F
PlutusV3                C, E, G                <vR C; <Dij. E; G
PlutusV4                G                      G
======================  =====================  ============================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ..semantics import BuiltinCaser, BuiltinSemanticsVariant
from .machine_parameters import caser_for, semantics_variant_for
from .param_name import CostModelApplyWarn, tag_with_param_names, to_cost_model_params
from .versions import PlutusLedgerLanguage

__all__ = [
    "EvaluationContext",
    "MachineVariantParameters",
    "mk_dyn_evaluation_context",
    "mk_evaluation_context",
    "sem_vars_for",
]

_V = BuiltinSemanticsVariant

#: The semantics variants each language's evaluation context caches
#: (``mkEvaluationContext`` of ``PlutusLedgerApi.V{1,2,3,4}.EvaluationContext``).
_SEM_VARS: Dict[PlutusLedgerLanguage, Tuple[BuiltinSemanticsVariant, ...]] = {
    PlutusLedgerLanguage.PlutusV1: (_V.A, _V.B, _V.D, _V.F),
    PlutusLedgerLanguage.PlutusV2: (_V.A, _V.B, _V.D, _V.F),
    PlutusLedgerLanguage.PlutusV3: (_V.C, _V.E, _V.G),
    PlutusLedgerLanguage.PlutusV4: (_V.G,),
}


def sem_vars_for(ledger_language) -> Tuple[BuiltinSemanticsVariant, ...]:
    """The semantics variants ``mkEvaluationContext`` caches for ``ledger_language``."""
    return _SEM_VARS[PlutusLedgerLanguage(ledger_language)]


@dataclass(frozen=True)
class MachineVariantParameters:
    """``DefaultMachineVariantParameters``: the cost models of one semantics variant."""

    semantics_variant: BuiltinSemanticsVariant
    cek_machine_cost_model: object
    builtin_cost_model: object


@dataclass(frozen=True)
class EvaluationContext:
    """``EvaluationContext {ledgerLang, caserBuiltin, toSemVar, machParsCache}``."""

    ledger_language: PlutusLedgerLanguage
    caser_builtin: Callable[[int, tuple], BuiltinCaser]
    to_sem_var: Callable[[int], BuiltinSemanticsVariant]
    mach_pars_cache: Tuple[
        Tuple[BuiltinSemanticsVariant, MachineVariantParameters], ...
    ]

    def lookup(
        self, semvar: BuiltinSemanticsVariant
    ) -> Optional[MachineVariantParameters]:
        """``lookup semvar machParsCache``."""
        for v, pars in self.mach_pars_cache:
            if v == semvar:
                return pars
        return None


def mk_dyn_evaluation_context(
    ledger_language,
    to_caser: Callable[[int, tuple], BuiltinCaser],
    sem_vars: Sequence[BuiltinSemanticsVariant],
    to_sem_var: Callable[[int], BuiltinSemanticsVariant],
    cost_model_params: Dict[str, int],
) -> EvaluationContext:
    """``mkDynEvaluationContext ll toCaser semVars toSemVar newCMP``.

    Raises :class:`uplc.cost_model.CostModelApplyError` (the first variant
    whose model rejects the parameters, as ``for semVars`` stops at the
    first ``Left``).
    """
    from ..cost_model import cost_models_for_variant

    cache: List[Tuple[BuiltinSemanticsVariant, MachineVariantParameters]] = []
    for semvar in sem_vars:
        cek, builtin = cost_models_for_variant(semvar, cost_model_params)
        cache.append((semvar, MachineVariantParameters(semvar, cek, builtin)))
    return EvaluationContext(
        PlutusLedgerLanguage(ledger_language), to_caser, to_sem_var, tuple(cache)
    )


def mk_evaluation_context(
    ledger_language, ledger_params: Sequence[int]
) -> Tuple[EvaluationContext, List[CostModelApplyWarn]]:
    """``PlutusLedgerApi.V<n>.EvaluationContext.mkEvaluationContext`` for ``ledger_language``.

    ``ledger_params`` is the on-chain cost model (``[Int64]`` in ``ParamName``
    order). Returns the context and the ``CostModelApplyWarn`` s
    ``tagWithParamNames`` wrote (``MonadWriter``); raises
    :class:`uplc.cost_model.CostModelApplyError`.
    """
    ll = PlutusLedgerLanguage(ledger_language)
    tagged, warnings = tag_with_param_names(ll, ledger_params)
    ctx = mk_dyn_evaluation_context(
        ll,
        caser_for,
        _SEM_VARS[ll],
        lambda pv, _ll=ll: semantics_variant_for(_ll, pv),
        to_cost_model_params(tagged),
    )
    return ctx, warnings
