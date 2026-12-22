"""Builtin semantics variants and the casing of builtin values, as in plutus 1.71.0.0.

Haskell: ``data BuiltinSemanticsVariant DefaultFun`` in
``PlutusCore.Default.Builtins`` (plutus-core/plutus-core/src/PlutusCore/Default/Builtins.hs:1084-1093,
written ``Builtins.hs`` below). Each variant is a set of denotations and costing
choices for the builtins; ``toBuiltinMeaning semvar fun`` picks one. The
variants do not map one-to-one onto ledger languages:
:func:`uplc.ledger_api.machine_parameters.semantics_variant_for` maps a (ledger
language, protocol version) pair to a variant.

What depends on the variant (Builtins.hs:1100-2330, 2804-2818):

* ``ensurableInteger`` (variants D and E): the integer arguments of the integer
  arithmetic and comparison builtins (and of ``consByteString`` in its V1 form)
  are ``CInteger``, which fails to unlift outside
  ``[-2^262143, 2^262143 - 1]`` (``PlutusCore/Default/Universe/Cardano.hs``).
* ``ensurableByteString`` (variants D to G): most bytestring arguments are
  ``CByteString``, which fails to unlift above 65536 bytes; ``constrData``
  takes a ``Word64`` tag; the BLS ``scalarMul`` builtins check the 4096-bit
  scalar bound; ``writeBits`` fails on inputs over 4096 bytes; and
  ``shiftByteString``/``rotateByteString`` unlift their amount as ``Int``.
* ``consByteString`` (Builtins.hs:1313-1320): A, B, D and F reduce the byte
  modulo 256 (``fromIntegral``); C, E and G take a ``Word8``, which fails
  outside ``[0, 255]``.
* ``appendString``, ``equalsString`` and ``encodeUtf8`` (Builtins.hs:1541-1605):
  A to C cost a string by its number of characters, D to G by its UTF-8 length
  in bytes divided by 4 (``TextCostedByByteLength``, ExMemoryUsage.hs:337-342).

Every variant has a cost model (``cekCostModelForVariant``,
ExBudgetingDefaults.hs:144-152): A to E have their own, F uses D's and G uses E's.
"""

from __future__ import annotations

import enum

__all__ = [
    "BuiltinSemanticsVariant",
    "BuiltinCaser",
    "DEFAULT_SEMANTICS_VARIANT",
    "NEWEST_SEMANTICS_VARIANT",
    "cost_model_name_for_variant",
    "ensurable_integer",
    "ensurable_byte_string",
    "consbytestring_reduces_modulo_256",
    "strings_costed_by_byte_length",
    "MIN_BOUND_INTEGER",
    "MAX_BOUND_INTEGER",
    "MAX_BOUND_BYTESTRING",
]


class BuiltinSemanticsVariant(enum.IntEnum):
    """``BuiltinSemanticsVariant DefaultFun`` (Builtins.hs:1084-1093).

    Ordered as Haskell derives ``Ord``/``Enum``/``Bounded``: ``A < B < ... < G``.
    """

    A = 0
    B = 1
    C = 2
    D = 3
    E = 4
    F = 5
    G = 6

    @classmethod
    def from_name(cls, name: str) -> "BuiltinSemanticsVariant":
        """Accept ``"G"`` or ``"DefaultFunSemanticsVariantG"``."""
        name = name.strip()
        if name.startswith("DefaultFunSemanticsVariant"):
            name = name[len("DefaultFunSemanticsVariant") :]
        return cls[name.upper()]


#: ``def = maxBound`` (Builtins.hs:2564-2565): Haskell's default and the
#: variant the plutus-conformance suite and the ``uplc`` executable use.
NEWEST_SEMANTICS_VARIANT = BuiltinSemanticsVariant.G

#: The variant :func:`uplc.tools.eval` uses when none is given. uplc's default
#: cost model is the PlutusV3 network configuration of 2024-07-30 (protocol
#: version 9/10), whose variant is C (``PlutusLedgerApi.V3.EvaluationContext``,
#: ``pv < vanRossemPV``); uplc evaluated with C semantics before variants existed.
DEFAULT_SEMANTICS_VARIANT = BuiltinSemanticsVariant.C


def cost_model_name_for_variant(semvar: BuiltinSemanticsVariant) -> str:
    """The letter of the cost model a variant uses.

    ``cekCostModelForVariant`` / ``builtinCostModelFor``
    (ExBudgetingDefaults.hs:144-152, 243-253): F uses D's model and G uses E's.
    """
    semvar = BuiltinSemanticsVariant(semvar)
    if semvar == BuiltinSemanticsVariant.F:
        return "D"
    if semvar == BuiltinSemanticsVariant.G:
        return "E"
    return semvar.name


def ensurable_integer(semvar: BuiltinSemanticsVariant) -> bool:
    """``ensurableInteger`` (Builtins.hs:2804-2809): variants D and E."""
    return semvar in (BuiltinSemanticsVariant.D, BuiltinSemanticsVariant.E)


def ensurable_byte_string(semvar: BuiltinSemanticsVariant) -> bool:
    """``ensurableByteString`` (Builtins.hs:2811-2818): variants D to G."""
    return semvar >= BuiltinSemanticsVariant.D


def consbytestring_reduces_modulo_256(semvar: BuiltinSemanticsVariant) -> bool:
    """``consByteStringMeaning_V1`` (A, B, D, F) versus ``_V2`` (C, E, G).

    Builtins.hs:1313-1320.
    """
    return semvar in (
        BuiltinSemanticsVariant.A,
        BuiltinSemanticsVariant.B,
        BuiltinSemanticsVariant.D,
        BuiltinSemanticsVariant.F,
    )


def strings_costed_by_byte_length(semvar: BuiltinSemanticsVariant) -> bool:
    """``appendString``/``equalsString``/``encodeUtf8`` ``_V2`` (variants D to G).

    Builtins.hs:1541-1548, 1570-1577, 1598-1605.
    """
    return semvar >= BuiltinSemanticsVariant.D


#: ``minBoundInteger``/``maxBoundInteger`` (PlutusCore/Default/Universe/Cardano.hs:9-15).
MIN_BOUND_INTEGER = -(1 << 262143)
MAX_BOUND_INTEGER = (1 << 262143) - 1
#: ``maxBoundByteString`` (PlutusCore/Default/Universe/Cardano.hs:17-19).
MAX_BOUND_BYTESTRING = 65536


class BuiltinCaser(enum.Enum):
    """Which ``CaserBuiltin`` the machine uses for ``case`` on a builtin value.

    ``defaultCaserBuiltinFor`` (plutus-ledger-api
    PlutusLedgerApi/Common/Eval.hs:144-148):

    * ``UNAVAILABLE``: ``unavailableCaserBuiltin``, before ``vanRossemPV``
      (PlutusCore/Builtin/Case.hs:63-67): every ``case`` on a builtin value fails;
    * ``NO_DATA``: ``caseBuiltinNoData``, before ``dijkstraPV`` or for programs
      older than 1.2.0: ``case`` on ``Data`` fails;
    * ``FULL``: ``caseBuiltin`` (PlutusCore/Default/Universe.hs:982-1048).
    """

    UNAVAILABLE = "unavailable"
    NO_DATA = "no-data"
    FULL = "full"
