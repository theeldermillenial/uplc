"""Which builtin semantics variant and builtin caser a script is evaluated with.

Port of the variant selection in plutus-ledger-api 1.71.0.0:

* ``mkEvaluationContext`` of ``PlutusLedgerApi.V{1,2,3,4}.EvaluationContext``
  (``plutus-ledger-api/src/PlutusLedgerApi/V1/EvaluationContext.hs:57-64``,
  ``V2/EvaluationContext.hs:57-64``, ``V3/EvaluationContext.hs:48-58``,
  ``V4/EvaluationContext.hs:41-46``), the functions from protocol version to
  semantics variant the ledger evaluates with; ``machineParametersFor``
  (``PlutusLedgerApi/MachineParameters.hs:17-45``) has the same table;
* ``defaultCaserBuiltinFor`` (``PlutusLedgerApi/Common/Eval.hs:144-148``).

Note [Mapping of protocol versions and ledger languages to semantics variants]:

============  ======  ======  ======  ======
PV            V1      V2      V3      V4
============  ======  ======  ======  ======
< 9 (Chang)   A       A       --      --
9, 10         B       B       C       --
11 (vR)       D       D       E       --
>= 12 (Dij.)  F       F       G       G
============  ======  ======  ======  ======

PlutusV4 only exists from Dijkstra on; its evaluation context maps every
protocol version to G (``V4/EvaluationContext.hs:44-46``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from ..semantics import BuiltinCaser, BuiltinSemanticsVariant
from .protocol_versions import chang_pv, dijkstra_pv, van_rossem_pv
from .versions import PLC_VERSION_120, PlcVersion, PlutusLedgerLanguage

__all__ = [
    "MachineParameters",
    "caser_for",
    "machine_parameters_for",
    "semantics_variant_for",
]

_A = BuiltinSemanticsVariant.A
_B = BuiltinSemanticsVariant.B
_C = BuiltinSemanticsVariant.C
_D = BuiltinSemanticsVariant.D
_E = BuiltinSemanticsVariant.E
_F = BuiltinSemanticsVariant.F
_G = BuiltinSemanticsVariant.G


def semantics_variant_for(
    ledger_language: PlutusLedgerLanguage, protocol_version: int
) -> BuiltinSemanticsVariant:
    """The semantics variant the ledger evaluates a script of ``ledger_language`` with.

    ``protocol_version`` is the ledger's major protocol version.
    """
    ll = PlutusLedgerLanguage(ledger_language)
    pv = int(protocol_version)
    if ll in (PlutusLedgerLanguage.PlutusV1, PlutusLedgerLanguage.PlutusV2):
        if pv < chang_pv:
            return _A
        if pv < van_rossem_pv:
            return _B
        if pv < dijkstra_pv:
            return _D
        return _F
    if ll == PlutusLedgerLanguage.PlutusV3:
        if pv < van_rossem_pv:
            return _C
        if pv < dijkstra_pv:
            return _E
        return _G
    return _G


def caser_for(protocol_version: int, plc_version: PlcVersion) -> BuiltinCaser:
    """``defaultCaserBuiltinFor pv plcVersion`` (Eval.hs:144-148)."""
    pv = int(protocol_version)
    if pv < van_rossem_pv:
        return BuiltinCaser.UNAVAILABLE
    if pv < dijkstra_pv or tuple(plc_version) < PLC_VERSION_120:
        return BuiltinCaser.NO_DATA
    return BuiltinCaser.FULL


@dataclass(frozen=True)
class MachineParameters:
    """What the ledger evaluates a script with, for one (ledger language, protocol version).

    Haskell: the ``EvaluationContext`` entry ``mkDynEvaluationContext`` caches
    for the variant (``PlutusLedgerApi/Common/Eval.hs``), plus the caser of
    ``defaultCaserBuiltinFor``. Pass the fields to :func:`uplc.tools.eval`.
    """

    semantics_variant: BuiltinSemanticsVariant
    cek_machine_cost_model: object
    builtin_cost_model: object
    protocol_version: int

    def builtin_caser(self, plc_version: PlcVersion) -> BuiltinCaser:
        return caser_for(self.protocol_version, plc_version)


def machine_parameters_for(
    ledger_language: PlutusLedgerLanguage,
    protocol_version: int,
    ledger_params: Optional[Sequence[int]] = None,
) -> MachineParameters:
    """The machine parameters for ``ledger_language`` at ``protocol_version``.

    ``ledger_params`` is the on-chain cost model (the ledger's ``[Int64]``, in
    ``ParamName`` order). It goes through ``tagWithParamNames`` (missing
    parameters become ``maxBound``) and is applied onto the cost model of the
    semantics variant, as ``mkEvaluationContext`` does
    (:func:`uplc.ledger_api.evaluation_context.mk_evaluation_context` builds
    the whole context; this builds the one entry ``toSemVar pv`` selects).
    Without it the variant's default parameters are used.
    """
    from .evaluation_context import mk_dyn_evaluation_context
    from .param_name import tag_with_param_names, to_cost_model_params

    ll = PlutusLedgerLanguage(ledger_language)
    pv = int(protocol_version)
    semvar = semantics_variant_for(ll, pv)
    params = None
    if ledger_params is not None:
        tagged, _warnings = tag_with_param_names(ll, ledger_params)
        params = to_cost_model_params(tagged)
    # The evaluation context of ``mkEvaluationContext``, restricted to the one
    # variant ``toSemVar pv`` selects (the others are never looked up for pv).
    ctx = mk_dyn_evaluation_context(
        ll, caser_for, (semvar,), lambda p: semantics_variant_for(ll, p), params
    )
    pars = ctx.lookup(ctx.to_sem_var(pv))
    return MachineParameters(
        semvar, pars.cek_machine_cost_model, pars.builtin_cost_model, pv
    )
