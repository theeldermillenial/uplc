"""Haskell-exact rendering of Plutus Core terms, constants and errors.

* :mod:`uplc.pretty.doc`: the ``prettyprinter`` layout engine
  (``Prettyprinter.Internal`` 1.7.2) and ``Text.PrettyBy.Default.render``.
* :mod:`uplc.pretty.readable`: plutus-core 1.71.0.0's readable view of terms
  and constants (``prettyPlcReadable``), and Haskell's ``Show`` for strings.

The ledger exposes these texts: ``Cardano.Ledger.Plutus.Evaluate.
explainPlutusEvaluationError`` puts ``show`` of the
``PlutusLedgerApi.Common.Eval.EvaluationError`` into the ``PlutusFailure``
of a failed script, which a node returns to N2C clients.
"""
