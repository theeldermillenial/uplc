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
from .flat_decoder import FlatDecodeError  # noqa: F401 (kept importable from here)
from .flat_decoder import UplcDeserializer, decode_program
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


from .ledger_api.serialised_script import (  # noqa: E402
    CBORDeserialiseError,
    RemainderError,
    ScriptDecodeError,  # noqa: F401 (re-exported: uplc.tools.ScriptDecodeError)
    deserialise_script as _deserialise_script_ll,
    read_deserialise_failure_info as _failure_info,
)


def _unwrap_script_bytes(x_cbor: bytes):
    """The CBOR bytestring holding the flat program, and the bytes after it."""
    from .ledger_api.serialised_script import _CborFailure, _cbor_bytes

    try:
        flat, _end, rest = _cbor_bytes(x_cbor)
    except _CborFailure as f:
        raise CBORDeserialiseError(_failure_info(f.offset, f.message)) from None
    return flat, rest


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
                raise RemainderError(rest)
        else:
            flat = cbor2.loads(x_cbor)
    except cbor2.CBORError as e:
        raise CBORDeserialiseError(_failure_info(0, str(e))) from None
    if not isinstance(flat, bytes):
        raise CBORDeserialiseError(_failure_info(0, "expected bytes"))
    program = decode_program(flat, allow_trailing=not strict)
    if check_builtins:
        from .transformer.builtin_version_enforcer import BuiltinVersionEnforcer

        BuiltinVersionEnforcer().visit(program)
    return program


def _deserialise_script(x_cbor: bytes, ledger_language, protocol_version: int):
    """``deserialiseScript ll pv`` (:mod:`uplc.ledger_api.serialised_script`), the program."""
    return _deserialise_script_ll(ledger_language, protocol_version, x_cbor).program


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
