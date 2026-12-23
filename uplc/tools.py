import typing

import cbor2
import rply.errors

from .compiler_config import DEFAULT_CONFIG
from .cost_model import (
    default_budget,
    Budget,
    CekMachineCostModel,
    default_cek_machine_cost_model_plutus_v2,
    BuiltinCostModel,
    default_builtin_cost_model_plutus_v2,
    default_cek_machine_cost_model_plutus_v3,
    default_builtin_cost_model_plutus_v3,
)
from .lexer import strip_comments, Lexer
from .optimizer.deduplicate import Deduplicate
from .optimizer.inline_variables import InlineVariableOptimizer
from .optimizer.pre_apply_args import ApplyLambdaTransformer
from .optimizer.pre_evaluation import PreEvaluationOptimizer
from .optimizer.remove_force_delay import ForceDelayRemover
from .parser import Parser
from .machine import Machine
from .semantics import BuiltinCaser, BuiltinSemanticsVariant, DEFAULT_SEMANTICS_VARIANT
from .ast import AST, UPLCDialect, Program, plutus_cbor_dumps, PlutusByteString, Apply
from .flat_encoder import FlatEncodingVisitor, encode_program, encode_term
from .flat_decoder import FlatDecodeError, UplcDeserializer, decode_program
from .transformer.debrujin_variables import DeBrujinVariableTransformer
from .transformer.undebrujin_variables import UnDeBrujinVariableTransformer
from .transformer.unique_variables import UniqueVariableTransformer
from .transformer.plutus_version_enforcer import PlutusVersionEnforcer, UnsupportedTerm
from .util import NoOp


def flatten(x: Program) -> bytes:
    """Returns the properly CBOR wrapped program (``serialiseUPLC``).

    The flat encoding is Haskell's canonical one; variable names are resolved
    to de Bruijn indices on the way, without recursion.
    """
    if not isinstance(x, Program):
        # A bare term: uplc's optimisers measure sub-term sizes this way.
        return cbor2.dumps(encode_term(x))
    return cbor2.dumps(encode_program(x))


class ScriptDecodeError(ValueError):
    """``deserialiseScript`` failed (a phase-1 failure in the ledger).

    Haskell: ``PlutusLedgerApi.Common.SerialisedScript.ScriptDecodeError``;
    ``kind`` is the constructor (``CBORDeserialiseError``, ``RemainderError``
    or ``LedgerLanguageNotAvailableError``).
    """

    def __init__(self, kind: str, message: str):
        self.kind = kind
        super().__init__(f"{kind}: {message}")


def _unwrap_script_bytes(x_cbor: bytes):
    """The CBOR bytestring holding the flat program, and the bytes after it.

    ``decodeViaFlatWith`` reads one CBOR bytestring with cborg's (non-canonical)
    decoder; ``deserialiseFromBytes`` returns what follows it.
    """
    reader = cbor2.CBORTokenReader(
        x_cbor, allow_indefinite=True, allow_non_preferred=True
    )
    token = reader.peek_token()
    if token.major_type != 2:
        raise ScriptDecodeError(
            "CBORDeserialiseError", "expected a bytestring holding the script"
        )
    start, end = reader.skip_item()
    flat = cbor2.loads(x_cbor[start:end])
    return flat, x_cbor[end:]


def unflatten(
    x_cbor: bytes,
    *,
    strict: bool = False,
    check_builtins: bool = False,
    ledger_language=None,
    protocol_version: typing.Optional[int] = None,
) -> Program:
    """Returns the program from a singly-CBOR wrapped flat encoding.

    Variables get unique names ``v0, v1, ...``; an unbound de Bruijn index
    raises :class:`~uplc.flat_decoder.FreeVariableError`. Every decode
    failure is a ``ValueError`` (:class:`~uplc.flat_decoder.FlatDecodeError`
    for the flat part).

    Args:
        x_cbor: CBOR-wrapped flat-encoded UPLC program bytes.
        strict: If True, decode exactly as Haskell's flat decoder
            (``unflatWith``) does: nothing may follow the program's final
            filler. Also rejects bytes after the CBOR bytestring. If False
            (the default, for compatibility), trailing bytes are ignored.
        check_builtins: If True, verify all builtins in the program are
            available in the declared program version. Raises
            UnsupportedBuiltin if a builtin is used from a later version.
        ledger_language: A :class:`~uplc.ledger_api.versions.PlutusLedgerLanguage`
            (or its index). Together with ``protocol_version`` this runs the
            ledger's ``deserialiseScript``: the language must be available at
            the protocol version, the flat decoding is strict and checks
            builtin availability, constant type sizes and ``constr`` arity by
            (language, protocol version), and bytes after the CBOR bytestring
            are rejected except for PlutusV1 and PlutusV2. ``strict`` and
            ``check_builtins`` are ignored then. Failures raise
            :class:`ScriptDecodeError`.
        protocol_version: The major protocol version (required with
            ``ledger_language``).
    """
    if ledger_language is not None or protocol_version is not None:
        if ledger_language is None or protocol_version is None:
            raise TypeError("give both ledger_language and protocol_version")
        return _deserialise_script(x_cbor, ledger_language, protocol_version)
    try:
        if strict:
            flat, rest = _unwrap_script_bytes(x_cbor)
            if rest:
                raise ScriptDecodeError(
                    "RemainderError",
                    f"{len(rest)} bytes after the CBOR-wrapped script",
                )
        else:
            flat = cbor2.loads(x_cbor)
    except cbor2.CBORError as e:
        raise ScriptDecodeError("CBORDeserialiseError", str(e)) from None
    if not isinstance(flat, bytes):
        raise ScriptDecodeError(
            "CBORDeserialiseError", "expected a bytestring holding the script"
        )
    program = decode_program(flat, allow_trailing=not strict)
    if check_builtins:
        from .transformer.builtin_version_enforcer import BuiltinVersionEnforcer

        BuiltinVersionEnforcer().visit(program)
    return program


def _deserialise_script(x_cbor: bytes, ledger_language, protocol_version: int):
    """``deserialiseScript ll pv`` (PlutusLedgerApi.Common.SerialisedScript), un-de-Bruijned."""
    from .ledger_api import versions as v
    from .universe import default_uni_size, pretty_uni

    ll = v.PlutusLedgerLanguage(ledger_language)
    pv = protocol_version
    intro = v.ledger_language_introduced_in(ll)
    if not intro <= pv:
        raise ScriptDecodeError(
            "LedgerLanguageNotAvailableError",
            f"{ll.name} is introduced in protocol version {intro}, "
            f"the current protocol version is {pv}",
        )
    available = v.builtins_available_in(ll, pv)
    bounds = v.max_bounds_by_pv(pv)

    def check_constant(uni):
        if default_uni_size(uni) <= bounds.header:
            return None
        return (
            f"Constant of type {pretty_uni(uni)} is not available in "
            f"protocol version {pv}"
        )

    def check_builtin(fun):
        name = v.haskell_builtin_name(fun)
        if name in available:
            return None
        return (
            f"Builtin function {name} is not available in language {ll.name} "
            f"at and protocol version {pv}"
        )

    def check_constr(n):
        if n <= bounds.constr:
            return None
        return f"constr with {n} fields is not available in protocol version {pv}"

    try:
        flat, rest = _unwrap_script_bytes(x_cbor)
        program = decode_program(
            flat,
            check_constant=check_constant,
            check_builtin=check_builtin,
            check_constr=check_constr,
            allow_free=True,
        )
    except ScriptDecodeError:
        raise
    except (FlatDecodeError, cbor2.CBORError) as e:
        raise ScriptDecodeError("CBORDeserialiseError", str(e)) from None
    if rest and ll not in (
        v.PlutusLedgerLanguage.PlutusV1,
        v.PlutusLedgerLanguage.PlutusV2,
    ):
        raise ScriptDecodeError(
            "RemainderError",
            f"Script was successfully deserialised, but {len(rest)} more bytes "
            f"were encountered after the script's position.",
        )
    return program


def parse(s: str, filename=None):
    """
    Parses the given UPLC program and returns the AST
    """
    s = strip_comments(s)
    l = Lexer().get_lexer()
    p = Parser().get_parser()
    try:
        tks = l.lex(s)
        program = p.parse(tks)
        PlutusVersionEnforcer().visit(program)
    except UnsupportedTerm as e:
        raise SyntaxError(
            f"Parsing failed, unsupported term: {e.message}",
        ) from None
    except rply.errors.LexingError as e:
        source = s.splitlines()[e.source_pos.lineno - 1]
        raise SyntaxError(
            f"Lexing failed, invalid token: {e.message}",
            (filename, e.source_pos.lineno, e.source_pos.colno, source),
        ) from None
    except rply.errors.ParsingError as e:
        source = s.splitlines()[e.source_pos.lineno - 1] if s else ""
        raise SyntaxError(
            f"Parsing failed, invalid production: {e.message}",
            (filename, e.source_pos.lineno, e.source_pos.colno, source),
        ) from None
    return program


def apply(code: Program, *args: AST) -> Program:
    """
    Applies the given arguments to the given code and returns the program
    """
    version = code.version
    code = code.term
    for d in args:
        code = Apply(code, d)
    code = Program(version, code)
    return code


def eval(
    u: AST,
    *args: AST,
    budget: Budget = default_budget(),
    cek_machine_cost_model: CekMachineCostModel = default_cek_machine_cost_model_plutus_v3(),
    builtin_cost_model: BuiltinCostModel = default_builtin_cost_model_plutus_v3(),
    semantics_variant: BuiltinSemanticsVariant = DEFAULT_SEMANTICS_VARIANT,
    builtin_caser: typing.Optional[BuiltinCaser] = None,
):
    """
    Evaluates the given UPLC program and returns the result

    :param semantics_variant: the builtin semantics variant (A to G). The
        default, C, is the variant of the default cost model (the PlutusV3
        network configuration before protocol version 11). To evaluate as the
        ledger does, take the variant from
        :func:`uplc.ledger_api.machine_parameters.semantics_variant_for` and the
        cost models from :func:`uplc.cost_model.builtin_cost_model_for_variant`
        and :func:`uplc.cost_model.cek_machine_cost_model_for_variant` (with the
        on-chain parameters applied).
    :param builtin_caser: how ``case`` treats builtin values; ``None`` picks it
        from the program version at the newest protocol version.
    """
    m = Machine(
        budget,
        cek_machine_cost_model,
        builtin_cost_model,
        semantics_variant=semantics_variant,
        builtin_caser=builtin_caser,
    )
    if not isinstance(u, Program):
        u = Program((1, 1, 0), u)
    u = apply(u, *args)
    return m.eval(u)


def dumps(u: AST, dialect=UPLCDialect.Plutus):
    """
    Print the AST as UPLC code, in plutus-core's textual syntax
    (the only :class:`UPLCDialect`; any other value raises ``ValueError``).
    """
    UPLCDialect(dialect)
    return u.dumps()


def compile(
    x: Program,
    config=DEFAULT_CONFIG,
) -> Program:
    """
    Returns compiled UPLC code in... UPLC
    This is useful for applying low-level optimizations to the program
    :param x: the program to compile
    """
    # pre-processing: ensure that the input has unique variable names for later steps
    for step in [
        UniqueVariableTransformer() if config.unique_variable_names else NoOp(),
    ]:
        x = step.visit(x)
    prev_dump = None
    new_dump = x.dumps()
    while prev_dump != new_dump:
        for step in [
            (
                PreEvaluationOptimizer(
                    skip_traces=config.constant_folding_keep_traces is None
                    or config.constant_folding_keep_traces
                )
                if config.constant_folding
                else NoOp()
            ),
            ForceDelayRemover() if config.remove_force_delay else NoOp(),
            (
                ApplyLambdaTransformer(max_increase=config.fold_apply_lambda_increase)
                if config.unique_variable_names
                and config.fold_apply_lambda_increase is not None
                else NoOp()
            ),
            (
                Deduplicate()
                if config.unique_variable_names and config.deduplicate is not None
                else NoOp()
            ),
            (
                InlineVariableOptimizer()
                if config.unique_variable_names and config.inline_variables
                else NoOp()
            ),
        ]:
            x = step.visit(x)
        prev_dump = new_dump
        new_dump = x.dumps()
    # post-processing: ensure that the output has unique variable names (and minimal)
    for step in [
        UniqueVariableTransformer() if config.unique_variable_names else NoOp(),
    ]:
        x = step.visit(x)
    return x
