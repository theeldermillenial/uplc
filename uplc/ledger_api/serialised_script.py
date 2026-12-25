"""Script (de)serialisation for the ledger, as plutus-ledger-api 1.71.0.0 has it.

Haskell: ``PlutusLedgerApi.Common.SerialisedScript`` and
``Codec.Extras.SerialiseViaFlat`` (plutus-core).

* :class:`ScriptDecodeError` and its four constructors
  (``CBORDeserialiseError``, ``RemainderError``,
  ``LedgerLanguageNotAvailableError``, ``PlutusCoreLanguageNotAvailableError``),
  with Haskell's ``Show`` (:meth:`ScriptDecodeError.show`, what the ledger
  prints inside ``CodecError``) and ``Pretty`` (``str()``);
* :class:`DeserialiseFailureInfo` / ``DeserialiseFailureReason`` and
  ``readDeserialiseFailureInfo``;
* :func:`script_cbor_decoder` (``scriptCBORDecoder``): one CBOR bytestring
  holding the flat program, decoded with the (language, protocol version)
  checks on builtins, constant type sizes and ``constr`` arity;
* :func:`deserialise_script` (``deserialiseScript``), giving a
  :class:`ScriptForEvaluation`;
* :func:`serialise_uplc` / :func:`unchecked_deserialise_uplc`.

The CBOR layer follows cborg's ``decodeBytes``: one definite-length CBOR
bytestring (non-canonical length headers accepted, the indefinite-length form
rejected), with cborg's failure offsets. A flat failure inside it
reaches cborg as ``fail (show decodeException)``; Haskell's ``Show`` of the
flat ``DecodeException`` holds raw memory addresses (``Ptr Word8``), so its
text differs between runs of the same Haskell node and is not reproduced:
uplc keeps the decoder's message (see the gaps page).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union

from ..ast import Program
from ..flat_decoder import FlatDecodeError, decode_program
from ..pretty.hshow import con, record, show_bytes, show_int, show_string
from . import versions as _v
from .versions import PlutusLedgerLanguage

__all__ = [
    "CBORDeserialiseError",
    "DeserialiseFailureInfo",
    "EndOfInput",
    "ExpectedBytes",
    "LedgerLanguageNotAvailableError",
    "OtherReason",
    "PlutusCoreLanguageNotAvailableError",
    "RemainderError",
    "ScriptDecodeError",
    "ScriptForEvaluation",
    "deserialise_script",
    "read_deserialise_failure_info",
    "script_cbor_decoder",
    "serialise_uplc",
    "show_version",
    "pretty_version",
    "unchecked_deserialise_uplc",
]


# --- Codec.Extras.SerialiseViaFlat -----------------------------------------------------


class _Reason:
    """``DeserialiseFailureReason``."""

    def show(self, d: int = 0) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def pretty(self) -> str:  # pragma: no cover - abstract
        raise NotImplementedError


class _EndOfInput(_Reason):
    """``EndOfInput``: not enough input provided."""

    def show(self, d: int = 0) -> str:
        return "EndOfInput"

    def pretty(self) -> str:
        return "reached the end of input while more data was expected."

    def __eq__(self, other) -> bool:
        return type(other) is _EndOfInput

    def __hash__(self) -> int:
        return hash("EndOfInput")

    def __repr__(self) -> str:
        return "EndOfInput"


class _ExpectedBytes(_Reason):
    """``ExpectedBytes``: the bytes inside the input are malformed."""

    def show(self, d: int = 0) -> str:
        return "ExpectedBytes"

    def pretty(self) -> str:
        return "the bytes inside the input are malformed."

    def __eq__(self, other) -> bool:
        return type(other) is _ExpectedBytes

    def __hash__(self) -> int:
        return hash("ExpectedBytes")

    def __repr__(self) -> str:
        return "ExpectedBytes"


@dataclass(frozen=True)
class OtherReason(_Reason):
    """``OtherReason String``: any other failure, with cborg's message."""

    message: str

    def show(self, d: int = 0) -> str:
        return con("OtherReason", [show_string(self.message)], d)

    def pretty(self) -> str:
        return self.message


EndOfInput = _EndOfInput()
ExpectedBytes = _ExpectedBytes()
DeserialiseFailureReason = Union[_EndOfInput, _ExpectedBytes, OtherReason]


@dataclass(frozen=True)
class DeserialiseFailureInfo:
    """``DeserialiseFailureInfo {dfOffset, dfReason}`` (derived ``Eq``, ``Show``)."""

    offset: int
    reason: DeserialiseFailureReason

    def show(self, d: int = 0) -> str:
        return record(
            "DeserialiseFailureInfo",
            [("dfOffset", show_int(self.offset)), ("dfReason", self.reason.show())],
            d,
        )

    def pretty(self) -> str:
        return (
            f"CBOR deserialisation failed at the offset {self.offset} "
            f"for the following reason: {self.reason.pretty()}"
        )


def read_deserialise_failure_info(offset: int, message: str) -> DeserialiseFailureInfo:
    """``readDeserialiseFailureInfo``: cborg's two messages of ``decodeBytes`` become reasons."""
    if message == "end of input":
        reason: DeserialiseFailureReason = EndOfInput
    elif message == "expected bytes":
        reason = ExpectedBytes
    else:
        reason = OtherReason(message)
    return DeserialiseFailureInfo(offset, reason)


# --- versions ------------------------------------------------------------------------


def show_version(version, d: int = 0) -> str:
    """``show`` of a Plutus Core ``Version`` (a derived record)."""
    major, minor, patch = version
    return record(
        "Version",
        [
            ("_versionMajor", str(major)),
            ("_versionMinor", str(minor)),
            ("_versionPatch", str(patch)),
        ],
        d,
    )


def pretty_version(version) -> str:
    """``pretty (Version i j k) = i <> "." <> j <> "." <> k``."""
    return ".".join(str(x) for x in version)


# --- ScriptDecodeError -----------------------------------------------------------------


class ScriptDecodeError(ValueError):
    """``ScriptDecodeError`` (a phase-1 failure in the ledger).

    ``str()`` is Haskell's ``Pretty`` text and :meth:`show` its derived
    ``Show``, which the ledger quotes in ``CodecError``. :attr:`kind` is the
    constructor's name.
    """

    @property
    def kind(self) -> str:
        return type(self).__name__

    def show(self, d: int = 0) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def pretty(self) -> str:
        return str(self)

    def __eq__(self, other) -> bool:
        return type(self) is type(other) and self.args == other.args

    def __hash__(self) -> int:
        return hash((type(self), self.args))


class CBORDeserialiseError(ScriptDecodeError):
    """``CBORDeserialiseError !DeserialiseFailureInfo``: the CBOR or flat layer failed."""

    def __init__(self, info: DeserialiseFailureInfo):
        self.info = info
        super().__init__(info)

    def show(self, d: int = 0) -> str:
        return con("CBORDeserialiseError", [self.info.show(11)], d)

    def __str__(self) -> str:
        return "Failed to deserialise a script: " + self.info.pretty()


class RemainderError(ScriptDecodeError):
    """``RemainderError !BSL.ByteString``: bytes after the script (not for PlutusV1/V2)."""

    def __init__(self, remainder: bytes):
        self.remainder = bytes(remainder)
        super().__init__(self.remainder)

    def show(self, d: int = 0) -> str:
        return con("RemainderError", [show_bytes(self.remainder, 11)], d)

    def __str__(self) -> str:
        return (
            f"Script was successfully deserialised, but {len(self.remainder)} more "
            "bytes were encountered after the script's position."
        )


class LedgerLanguageNotAvailableError(ScriptDecodeError):
    """``LedgerLanguageNotAvailableError {sdeAffectedLang, sdeIntroPv, sdeThisPv}``."""

    def __init__(self, affected_lang, intro_pv: int, this_pv: int):
        self.affected_lang = PlutusLedgerLanguage(affected_lang)
        self.intro_pv = intro_pv
        self.this_pv = this_pv
        super().__init__(self.affected_lang, intro_pv, this_pv)

    def show(self, d: int = 0) -> str:
        return record(
            "LedgerLanguageNotAvailableError",
            [
                ("sdeAffectedLang", self.affected_lang.name),
                ("sdeIntroPv", str(self.intro_pv)),
                ("sdeThisPv", str(self.this_pv)),
            ],
            d,
        )

    def __str__(self) -> str:
        return (
            "Your script has a Plutus Ledger Language version of "
            f"{self.affected_lang.name}. This is not yet supported by the current "
            f"major protocol version {self.this_pv}. The major protocol version that "
            f"introduces this Plutus Ledger Language is {self.intro_pv}."
        )


class PlutusCoreLanguageNotAvailableError(ScriptDecodeError):
    """``PlutusCoreLanguageNotAvailableError {sdeAffectedVersion, sdeThisLang, sdeThisPv}``."""

    def __init__(self, affected_version, this_lang, this_pv: int):
        self.affected_version = tuple(affected_version)
        self.this_lang = PlutusLedgerLanguage(this_lang)
        self.this_pv = this_pv
        super().__init__(self.affected_version, self.this_lang, this_pv)

    def show(self, d: int = 0) -> str:
        return record(
            "PlutusCoreLanguageNotAvailableError",
            [
                ("sdeAffectedVersion", show_version(self.affected_version)),
                ("sdeThisLang", self.this_lang.name),
                ("sdeThisPv", str(self.this_pv)),
            ],
            d,
        )

    def __str__(self) -> str:
        return (
            "Your script has a Plutus Core version of "
            f"{pretty_version(self.affected_version)}. This is not supported in "
            f"{self.this_lang.name} and major protocol version {self.this_pv}."
        )


# --- ScriptForEvaluation ---------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class ScriptForEvaluation:
    """``UnsafeScriptForEvaluation !SerialisedScript !ScriptNamedDeBruijn``.

    Only :func:`deserialise_script` makes one. ``program`` is the decoded
    program (uplc names its variables; a variable no lambda binds is named
    ``free_<index>``, as the flat decoder keeps it).
    """

    serialised: bytes
    program: Program


# --- the CBOR layer (cborg's decodeBytes) ----------------------------------------------


def _cbor_bytes(x_cbor: bytes):
    """``CBOR.decodeBytes`` then the rest: (flat bytes, CBOR end offset, remainder).

    Failures are ``(offset, cborg message)`` pairs, as ``deserialiseFromBytes``
    reports them. cborg's ``decodeBytes`` (``Codec.CBOR.Read``, the
    ``ConsumeBytes`` case) takes one *definite-length* bytestring token only:

    * no input, or a header cut short, is ``"end of input"`` at offset 0;
    * any other first token is ``"expected bytes"`` at offset 0: another
      major type, a tag, the reserved additional information 28-30, and the
      indefinite-length bytestring 0x5f (that is ``TkBytesBegin``, which only
      ``decodeBytesIndef`` takes);
    * a 64-bit length of 2^63 or more does not fit cborg's ``Int`` and is
      ``"expected bytes"`` at offset 0;
    * a payload shorter than the header says is ``"end of input"`` at the
      offset just after the header.

    Every case above was checked against plutus-ledger-api 1.71.0.0's
    ``deserialiseScript`` (see ``tests/test_ledger_api_eval.py``).
    """
    if not x_cbor:
        raise _CborFailure(0, "end of input")
    initial = x_cbor[0]
    info = initial & 0x1F
    if initial >> 5 != 2 or info >= 28:
        raise _CborFailure(0, "expected bytes")
    if info < 24:
        header, length = 1, info
    else:
        header = 1 + (1 << (info - 24))
        if len(x_cbor) < header:
            raise _CborFailure(0, "end of input")
        length = int.from_bytes(x_cbor[1:header], "big")
        if length >= 1 << 63:
            raise _CborFailure(0, "expected bytes")
    end = header + length
    if len(x_cbor) < end:
        raise _CborFailure(header, "end of input")
    return x_cbor[header:end], end, x_cbor[end:]


class _CborFailure(Exception):
    def __init__(self, offset: int, message: str):
        self.offset = offset
        self.message = message


def script_cbor_decoder(ledger_language, protocol_version: int):
    """``scriptCBORDecoder ll pv``: a decoder of serialised scripts.

    Returns a function from the serialised bytes to ``(program, remainder)``,
    raising :class:`CBORDeserialiseError`. The flat decoder checks every
    builtin against ``builtinsAvailableIn ll pv``, every constant's type size
    against ``mbHeader (maxBoundsByPV pv)`` and every ``constr``'s arity
    against ``mbConstr``, failing with Haskell's messages (``show (pretty x)``
    of a ``Doc`` is its rendering, unquoted).
    """
    from ..universe import default_uni_size

    ll = PlutusLedgerLanguage(ledger_language)
    pv = protocol_version
    available = _v.builtins_available_in(ll, pv)
    bounds = _v.max_bounds_by_pv(pv)

    def check_constant(uni):
        if default_uni_size(uni) <= bounds.header:
            return None
        return (
            f"Constant of type {_pretty_uni(uni)} is not available in "
            f"protocol version {pv}"
        )

    def check_builtin(fun):
        name = _v.haskell_builtin_name(fun)
        if name in available:
            return None
        return (
            f"Builtin function {name} is not available in language "
            f"{ll.name} at and protocol version {pv}"
        )

    def check_constr(n):
        if n <= bounds.constr:
            return None
        return f"constr with {n} fields is not available in protocol version {pv}"

    def decode(x_cbor: bytes):
        try:
            flat, end, rest = _cbor_bytes(x_cbor)
            try:
                program = decode_program(
                    flat,
                    check_constant=check_constant,
                    check_builtin=check_builtin,
                    check_constr=check_constr,
                    allow_free=True,
                )
            except FlatDecodeError as e:
                # ``fromRightM (fail . show)`` after ``decodeBytes``: cborg reports
                # the failure where the bytestring ended.
                raise _CborFailure(end, str(e)) from None
        except _CborFailure as f:
            raise CBORDeserialiseError(
                read_deserialise_failure_info(f.offset, f.message)
            ) from None
        return program, rest

    return decode


def _pretty_uni(uni) -> str:
    """``pretty uni`` (``prettyBy juxtRenderContext``): applications in parentheses."""
    from ..universe import pretty_uni

    return pretty_uni(uni)


def deserialise_script(
    ledger_language, protocol_version: int, serialised: bytes
) -> ScriptForEvaluation:
    """``deserialiseScript ll pv sScript`` (phase 1).

    1. the ledger language must be available: ``ledgerLanguageIntroducedIn ll
       <= pv``, else :class:`LedgerLanguageNotAvailableError`;
    2. :func:`script_cbor_decoder` decodes it (:class:`CBORDeserialiseError`);
    3. bytes after the CBOR bytestring are a :class:`RemainderError`, except
       for PlutusV1 and PlutusV2, which allow them.
    """
    ll = PlutusLedgerLanguage(ledger_language)
    pv = protocol_version
    intro = _v.ledger_language_introduced_in(ll)
    if not intro <= pv:
        raise LedgerLanguageNotAvailableError(ll, intro, pv)
    serialised = bytes(serialised)
    program, rest = script_cbor_decoder(ll, pv)(serialised)
    if rest and ll not in (
        PlutusLedgerLanguage.PlutusV1,
        PlutusLedgerLanguage.PlutusV2,
    ):
        raise RemainderError(rest)
    return ScriptForEvaluation(serialised, program)


def serialise_uplc(program: Program) -> bytes:
    """``serialiseUPLC``: the flat program wrapped in one CBOR bytestring."""
    from ..tools import flatten

    return flatten(program)


def unchecked_deserialise_uplc(serialised: bytes) -> Program:
    """``uncheckedDeserialiseUPLC``: decode without the ledger's checks.

    Haskell's ``deserialise`` also fails on bytes after the CBOR item; any
    failure raises :class:`CBORDeserialiseError`.
    """
    try:
        flat, end, rest = _cbor_bytes(bytes(serialised))
        if rest:
            raise _CborFailure(end, "trailing data")
        try:
            return decode_program(flat, allow_free=True)
        except FlatDecodeError as e:
            raise _CborFailure(end, str(e)) from None
    except _CborFailure as f:
        raise CBORDeserialiseError(
            read_deserialise_failure_info(f.offset, f.message)
        ) from None
