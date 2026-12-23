"""Cases for ``tests/golden/ledger_api_1.71.0.0.golden.json`` (not recorded yet).

The golden pins :mod:`uplc.ledger_api` against plutus-ledger-api 1.71.0.0 as
cardano-node 11.2.4 links it, through three ``plutus.*`` operations of the
vibe-node ledger oracle (``infra/ledger-oracle``, JSON lines; the operations
are specified in ``record_ledger_api.py`` and are not built yet):

* ``deserialise_script``: ``deserialiseScript ll pv bytes``, the error's
  ``show`` and ``pretty`` (the cborg cases of
  ``Spec/CBOR/DeserialiseFailureInfo.hs`` run through the real decoder,
  remainders, unavailable languages, builtins, constant sizes and ``constr``);
* ``mk_evaluation_context``: ``V<n>.mkEvaluationContext params``, its
  warnings (``pretty``) or error (``show``/``pretty``);
* ``evaluate_script``: ``deserialiseScript`` then
  ``evaluateScriptRestricting`` (or ``Counting``) with the logs, the budget
  and ``show`` of the ``EvaluationError``: the text the ledger's
  ``PlutusFailure`` quotes, with ``NamedDeBruijn`` names.

Each case is plain data; the scripts are built here with uplc's flat encoder
only to have bytes to send: the verdicts and texts come from Haskell.
"""

from __future__ import annotations

import cbor2

from uplc.ast import (
    Apply,
    BuiltIn,
    BuiltInFun,
    BuiltinByteString,
    BuiltinInteger,
    BuiltinList,
    BuiltinString,
    BuiltinUnit,
    Case,
    Constr,
    Delay,
    Error,
    Force,
    Lambda,
    PlutusConstr,
    PlutusInteger,
    Program,
    Variable,
    plutus_cbor_dumps,
)
from uplc.cost_model import default_cost_model_params_for_variant
from uplc.flat_encoder import encode_program
from uplc.ledger_api.machine_parameters import semantics_variant_for
from uplc.ledger_api.param_name import param_names
from uplc.ledger_api.versions import PlutusLedgerLanguage as LL

V100, V110, V120 = (1, 0, 0), (1, 1, 0), (1, 2, 0)


def _flat(version, term) -> bytes:
    return encode_program(Program(version, term), named=False)


def _script(version, term) -> bytes:
    """``serialiseUPLC``: the flat program in one canonical CBOR bytestring."""
    return cbor2.dumps(_flat(version, term))


def _v(i: int) -> Variable:
    return Variable(str(i))


def _lam(body) -> Lambda:
    return Lambda("_", body)


def _app(f, *xs):
    for x in xs:
        f = Apply(f, x)
    return f


def _cbor_bytes_header(n: int, width: int) -> bytes:
    """A major-type-2 header for length ``n`` in a ``width``-byte argument (non-canonical)."""
    if width == 1:
        return bytes([0x58, n])
    if width == 2:
        return bytes([0x59]) + n.to_bytes(2, "big")
    return bytes([0x5A]) + n.to_bytes(4, "big")


def _nested_list_type_constant(depth: int):
    c = BuiltinInteger(1)
    for _ in range(depth):
        c = BuiltinList([c])
    return c


def ledger_params(ll, pv) -> list:
    """The ``[Int64]`` cost model: the default of ``ll``'s variant at ``pv``, ParamName order."""
    defaults = default_cost_model_params_for_variant(semantics_variant_for(ll, pv))
    return [defaults[n] for n in param_names(ll)]


UNIT_V3 = _script(V110, BuiltinUnit())


def deserialise_cases() -> dict:
    """``name -> {"ll", "pv", "hex"}``."""
    c: dict = {}

    def add(name, ll, pv, data: bytes):
        assert name not in c, name
        c[name] = {"ll": LL(ll).name, "pv": pv, "hex": data.hex()}

    flat = _flat(V110, BuiltinUnit())
    # The CBOR layer (cborg's decodeBytes, readDeserialiseFailureInfo).
    add("cbor_empty", LL.PlutusV3, 10, b"")
    add("cbor_reserved_5c", LL.PlutusV3, 10, bytes([0x5C]))
    add("cbor_not_bytes", LL.PlutusV3, 10, bytes([0x01]))
    add("cbor_text_string", LL.PlutusV3, 10, cbor2.dumps("abc"))
    add("cbor_truncated", LL.PlutusV3, 10, bytes([0x4A, 0x01, 0x02]))
    add("cbor_indefinite_bytes", LL.PlutusV3, 10, b"\x5f" + cbor2.dumps(flat) + b"\xff")
    add(
        "cbor_indefinite_two_chunks",
        LL.PlutusV3,
        10,
        b"\x5f" + cbor2.dumps(flat[:1]) + cbor2.dumps(flat[1:]) + b"\xff",
    )
    add(
        "cbor_non_canonical_1", LL.PlutusV3, 10, _cbor_bytes_header(len(flat), 1) + flat
    )
    add(
        "cbor_non_canonical_4", LL.PlutusV3, 10, _cbor_bytes_header(len(flat), 4) + flat
    )
    add("cbor_tagged", LL.PlutusV3, 10, b"\xd8\x18" + UNIT_V3)
    # Remainders: allowed for PlutusV1 and PlutusV2 only.
    for ll in (LL.PlutusV1, LL.PlutusV2, LL.PlutusV3):
        add(f"remainder_{ll.name}", ll, 10, _script(V100, BuiltinUnit()) + b"\x00\x01")
    add("remainder_V3_one", LL.PlutusV3, 10, UNIT_V3 + b"\xff")
    add("remainder_V4", LL.PlutusV4, 12, _script(V110, BuiltinUnit()) + b"\x00")
    # Ledger languages not yet available.
    add("lang_V2_at_6", LL.PlutusV2, 6, _script(V100, BuiltinUnit()))
    add("lang_V3_at_8", LL.PlutusV3, 8, UNIT_V3)
    add("lang_V4_at_11", LL.PlutusV4, 11, UNIT_V3)
    add("lang_V1_at_4", LL.PlutusV1, 4, _script(V100, BuiltinUnit()))
    # Builtins not available (checkBuiltin).
    add(
        "builtin_serialiseData_V1_at_7",
        LL.PlutusV1,
        7,
        _script(V100, BuiltIn(BuiltInFun.SerialiseData)),
    )
    add(
        "builtin_bls_V2_at_10",
        LL.PlutusV2,
        10,
        _script(V100, BuiltIn(BuiltInFun.Bls12_381_G1_Add)),
    )
    add(
        "builtin_bls_V2_at_11",
        LL.PlutusV2,
        11,
        _script(V100, BuiltIn(BuiltInFun.Bls12_381_G1_Add)),
    )
    add(
        "builtin_dropList_V3_at_10",
        LL.PlutusV3,
        10,
        _script(V110, BuiltIn(BuiltInFun.DropList)),
    )
    add(
        "builtin_dropList_V3_at_11",
        LL.PlutusV3,
        11,
        _script(V110, BuiltIn(BuiltInFun.DropList)),
    )
    # Constant type sizes (checkConstant, mbHeader) and constr arity (checkConstr).
    for depth in (4, 8, 16):
        add(
            f"constant_list_depth_{depth}",
            LL.PlutusV3,
            10,
            _script(V110, _nested_list_type_constant(depth)),
        )
    add(
        "constr_fields_V3",
        LL.PlutusV3,
        10,
        _script(V110, Constr(0, [BuiltinUnit()] * 3)),
    )
    add("constr_in_100_V1_at_8", LL.PlutusV1, 8, _script(V100, Constr(0, [])))
    # The flat layer: these fail with ``show`` of a flat DecodeException,
    # which holds memory addresses (compared up to them).
    add(
        "flat_bad_term_tag",
        LL.PlutusV3,
        10,
        cbor2.dumps(bytes([0x01, 0x01, 0x00, 0xF0])),
    )
    add("flat_truncated", LL.PlutusV3, 10, cbor2.dumps(flat[:-1]))
    add("flat_trailing", LL.PlutusV3, 10, cbor2.dumps(flat + b"\x00"))
    add("flat_empty", LL.PlutusV3, 10, cbor2.dumps(b""))
    add("ok_V3_unit", LL.PlutusV3, 10, UNIT_V3)
    return c


def context_cases() -> dict:
    """``name -> {"ll", "params"}``: ``mkEvaluationContext``."""
    c: dict = {}
    for ll in LL:
        pv = 12 if ll == LL.PlutusV4 else 10
        p = ledger_params(ll, pv)
        c[f"exact_{ll.name}"] = {"ll": ll.name, "params": p}
        c[f"too_many_{ll.name}"] = {"ll": ll.name, "params": p + [1, 2]}
        c[f"too_few_{ll.name}"] = {"ll": ll.name, "params": p[:-3]}
    c["empty_V3"] = {"ll": "PlutusV3", "params": []}
    c["negative_V3"] = {
        "ll": "PlutusV3",
        "params": [-1] * len(param_names(LL.PlutusV3)),
    }
    return c


def _data_hex(d) -> str:
    return plutus_cbor_dumps(d).hex()


def evaluate_cases() -> dict:
    """``name -> {"ll", "pv", "hex", "args", "budget" | None, "verbose", "params"}``.

    ``budget`` is ``[cpu, mem]`` for ``evaluateScriptRestricting`` or ``None``
    for ``evaluateScriptCounting``; ``params`` is the cost model given to
    ``mkEvaluationContext``.
    """
    c: dict = {}

    def add(
        name,
        ll,
        pv,
        version,
        term,
        args=(),
        budget=(10_000_000_000, 14_000_000),
        verbose=False,
    ):
        assert name not in c, name
        c[name] = {
            "ll": LL(ll).name,
            "pv": pv,
            "hex": _script(version, term).hex(),
            "args": [_data_hex(a) for a in args],
            "budget": list(budget) if budget is not None else None,
            "verbose": verbose,
            "params": ledger_params(ll, pv),
        }

    unit = BuiltinUnit()
    trace = Force(BuiltIn(BuiltInFun.Trace))
    add("v3_unit", LL.PlutusV3, 10, V110, unit)
    add("v3_unit_counting", LL.PlutusV3, 10, V110, unit, budget=None)
    add("v3_integer", LL.PlutusV3, 10, V110, BuiltinInteger(1))
    add("v1_integer", LL.PlutusV1, 10, V100, BuiltinInteger(1))
    add("v2_lambda", LL.PlutusV2, 10, V100, _lam(_v(1)))
    add("v3_error", LL.PlutusV3, 10, V110, Error())
    add(
        "v3_trace_error_verbose",
        LL.PlutusV3,
        10,
        V110,
        Force(_app(trace, BuiltinString("hello"), Delay(Error()))),
        verbose=True,
    )
    add(
        "v3_trace_error_quiet",
        LL.PlutusV3,
        10,
        V110,
        Force(_app(trace, BuiltinString("hello"), Delay(Error()))),
    )
    add("v3_force_lambda", LL.PlutusV3, 10, V110, Force(_lam(_lam(_app(_v(1), _v(2))))))
    add("v3_free_top", LL.PlutusV3, 10, V110, _v(5))
    add("v3_free_under_lambda", LL.PlutusV3, 10, V110, _lam(_app(_v(1), _v(3))))
    add("v3_binder_shadow_ok", LL.PlutusV3, 10, V110, _app(_lam(_lam(unit)), unit))
    add(
        "v3_free_in_constr_reached",
        LL.PlutusV3,
        10,
        V110,
        Case(Constr(0, [_v(7)]), [_lam(_v(1))]),
    )
    add(
        "v3_free_in_constr_unreached",
        LL.PlutusV3,
        10,
        V110,
        Case(Constr(1, []), [_lam(_v(9)), unit]),
    )
    add("v1_plc110_at_8", LL.PlutusV1, 8, V110, unit)
    add("v3_plc100", LL.PlutusV3, 10, V100, unit)
    add(
        "v3_out_of_budget",
        LL.PlutusV3,
        10,
        V110,
        _app(_lam(_app(_v(1), _v(1))), _lam(_app(_v(1), _v(1)))),
        budget=(1_000_000, 10_000),
    )
    add("v3_startup_budget", LL.PlutusV3, 10, V110, unit, budget=(10, 10))
    add(
        "v3_type_mismatch",
        LL.PlutusV3,
        10,
        V110,
        _app(
            BuiltIn(BuiltInFun.AddInteger),
            BuiltinInteger(1),
            BuiltinByteString(b"\x00"),
        ),
    )
    add(
        "v3_divide_by_zero",
        LL.PlutusV3,
        10,
        V110,
        _app(BuiltIn(BuiltInFun.DivideInteger), BuiltinInteger(1), BuiltinInteger(0)),
    )
    add("v3_case_integer_pv10", LL.PlutusV3, 10, V110, Case(BuiltinInteger(0), [unit]))
    add("v3_case_integer_pv11", LL.PlutusV3, 11, V110, Case(BuiltinInteger(0), [unit]))
    add("v3_case_data_pv11", LL.PlutusV3, 11, V110, Case(PlutusInteger(0), [unit]))
    ctx = PlutusConstr(0, [PlutusInteger(42)])
    add("v3_arg_returned", LL.PlutusV3, 10, V110, _lam(_v(1)), args=[ctx])
    add("v3_arg_unit", LL.PlutusV3, 10, V110, _lam(unit), args=[ctx])
    add(
        "v1_three_args",
        LL.PlutusV1,
        10,
        V100,
        _lam(_lam(_lam(_v(3)))),
        args=[ctx, ctx, ctx],
    )
    add("v3_arg_in_error_cause", LL.PlutusV3, 10, V110, _lam(Force(_v(1))), args=[ctx])
    add(
        "v3_closure_cause",
        LL.PlutusV3,
        10,
        V110,
        _app(_lam(Force(_lam(_app(_v(1), _v(2))))), BuiltinInteger(-3)),
    )
    add("v4_unit", LL.PlutusV4, 12, V110, unit)
    add(
        "v4_case_data_120",
        LL.PlutusV4,
        12,
        V120,
        Case(
            PlutusInteger(0),
            [_lam(unit), _lam(unit), _lam(unit), _lam(unit), _lam(unit)],
        ),
    )
    add("v2_pv12_variant_F", LL.PlutusV2, 12, V100, Delay(unit))
    return c


DESERIALISE = deserialise_cases()
CONTEXTS = context_cases()
EVALUATE = evaluate_cases()
