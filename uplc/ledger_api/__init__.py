"""Port of the parts of plutus-ledger-api 1.71 (``PlutusLedgerApi.*``) uplc needs.

Ported from SteelSwap/vibe-node (#181,
packages/vibe-cardano/src/vibe/cardano/plutus/ledger_api/__init__.py@8ba5575);
released under the MIT licence by the copyright holder for inclusion in uplc.

Modules:

* :mod:`~uplc.ledger_api.protocol_versions`:
  ``PlutusLedgerApi.Common.ProtocolVersions`` (major protocol version names).
* :mod:`~uplc.ledger_api.versions`: ``PlutusLedgerApi.Common.Versions`` (which
  ledger languages, Plutus Core versions and builtins are available at each
  (ledger language, protocol version), and ``maxBoundsByPV``).
* :mod:`~uplc.ledger_api.param_name`: ``PlutusLedgerApi.Common.ParamName`` and
  ``PlutusLedgerApi.V{1,2,3,4}.ParamName`` (cost-model parameter names in
  on-chain order, ``tagWithParamNames``).
* :mod:`~uplc.ledger_api.machine_parameters`: the builtin semantics variant,
  cost models and builtin caser a script is evaluated with
  (``PlutusLedgerApi.V*.EvaluationContext``, ``PlutusLedgerApi.MachineParameters``,
  ``defaultCaserBuiltinFor``). Not ported from vibe-node.
* :mod:`~uplc.ledger_api.serialised_script`:
  ``PlutusLedgerApi.Common.SerialisedScript`` (``deserialiseScript``,
  ``ScriptDecodeError``, ``ScriptForEvaluation``).
* :mod:`~uplc.ledger_api.evaluation_context`: ``EvaluationContext`` and
  ``mkEvaluationContext`` of ``PlutusLedgerApi.V{1,2,3,4}.EvaluationContext``.
* :mod:`~uplc.ledger_api.eval`: ``PlutusLedgerApi.Common.Eval``
  (``EvaluationError``, ``evaluateScriptRestricting``,
  ``evaluateScriptCounting``).

:func:`uplc.tools.unflatten` uses :mod:`~uplc.ledger_api.versions` for the
``deserialiseScript`` checks (:mod:`~uplc.ledger_api.serialised_script`) when it
is given a ledger language and a protocol version.
"""

from .versions import PlutusLedgerLanguage

__all__ = ["PlutusLedgerLanguage"]
