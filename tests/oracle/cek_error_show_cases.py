"""Failing programs whose Haskell error text pins :mod:`uplc.pretty`.

``tests/golden/cek_error_show_1.71.0.0.golden.json`` holds what the plutus
1.71.0.0 ``uplc evaluate`` writes to stderr for each program below: ``hPrint
stderr err`` of the ``CekEvaluationException Name`` (plutus-executables
executables/uplc/Main.hs:841-842), which is ``render . prettyPlcReadable``
(``instance Show (ErrorWithCause err cause)``). That is the same ``Show``
the ledger's ``PlutusFailure`` text uses for ``CekError``, with names instead
of the ledger's ``NamedDeBruijn`` (see :data:`uplc.pretty.readable.UNIQUES`).

The cases cover every ``MachineError`` and ``CekUserError`` constructor the
machine raises, the readable layout (application spines and lambdas past the
80-column page, nesting, ``delay``/``force``/``constr``/``case``, parentheses
from fixities) and every constant type (the spine rules of
``PlutusCore.Pretty.PrettyConst``). The recorder is
``record_cek_error_show.py``; each case runs under semantics variant G (the
``uplc`` default) with an enormous restricting budget unless a budget is
given.
"""

from __future__ import annotations


def _app(f: str, *args: str) -> str:
    t = f
    for a in args:
        t = f"[{t} {a}]"
    return t


def _b(name: str, forces: int = 0) -> str:
    t = f"(builtin {name})"
    for _ in range(forces):
        t = f"(force {t})"
    return t


def _i(n: int) -> str:
    return f"(con integer {n})"


def _bs(h: str) -> str:
    return f"(con bytestring #{h})"


def _prog(t: str, version: str = "1.1.0") -> str:
    return f"(program {version} {t})"


def _fail_with(cause: str) -> str:
    """Apply a non-function (``1``) to ``cause`` so that ``cause`` is printed... as the argument.

    The cause of ``NonFunctionalApplicationMachineError`` is the head
    (``1``); to print an arbitrary value as the cause, force it instead:
    forcing a non-delay is ``NonPolymorphicInstantiationMachineError`` with the
    value itself as the cause.
    """
    return f"(force {cause})"


def cases() -> dict:
    """``name -> {"program": str, "budget": (cpu, mem) | None}``."""
    c: dict = {}

    def add(name: str, term: str, budget=None, version: str = "1.1.0") -> None:
        assert name not in c, name
        c[name] = {"program": _prog(term, version), "budget": budget}

    # --- every error constructor -------------------------------------------------
    add("error", "(error)")
    add("error_in_app", _app("(lam x (error))", _i(1)))
    add("divide_by_zero", _app(_b("divideInteger"), _i(1), _i(0)))
    add("head_empty", _app(_b("headList", 1), "(con (list integer) [])"))
    add("non_function", _app(_i(1), _i(2)))
    add("non_polymorphic", "(force (con integer 1))")
    add("builtin_term_expected", "(force (force (builtin ifThenElse)))")
    add(
        "unexpected_term_argument",
        _app(_b("ifThenElse"), "(con bool True)"),
    )
    add("unlift_mismatch", _app(_b("addInteger"), _i(1), _bs("00ff")))
    add("unlift_not_constant", _app(_b("addInteger"), _i(1), "(lam x x)"))
    add(
        "unlift_mismatch_list",
        _app(_b("addInteger"), "(con (list integer) [1])", _i(1)),
    )
    add("missing_case_branch", "(case (constr 3 (con integer 1)) (lam x x))")
    add("non_constr_scrutinee", "(case (lam x x) (lam x x))")
    add("case_builtin_bad_bool", "(case (con bool True) (con integer 1))")
    add(
        "out_of_budget",
        _app("(lam x [x x])", "(lam x [x x])"),
        budget=(100000, 100000),
    )
    add("out_of_budget_startup", "(con integer 1)", budget=(10, 10))

    # --- lambdas and binders ----------------------------------------------------------
    add("lambda_cause", _fail_with("(lam x (lam y (lam z [z y x])))"))
    add(
        "lambda_closure",
        "(force [(lam x (lam y [y x (con integer 7)])) (con bytestring #cafe)])",
    )
    add(
        "lambda_long_binders",
        _fail_with(
            "(lam aaaaaaaaaaaaaaaa (lam bbbbbbbbbbbbbbbbbbbb (lam cccccccccccccccccc "
            "(lam dddddddddddddddddddd (lam eeeeeeeeeeeeeeeeee [eeeeeeeeeeeeeeeeee "
            "dddddddddddddddddddd cccccccccccccccccc bbbbbbbbbbbbbbbbbbbb "
            "aaaaaaaaaaaaaaaa])))))"
        ),
    )
    add(
        "lambda_body_lambda_arg",
        _fail_with("(lam f [f (lam x x) (delay (lam y y))])"),
    )
    add("delay_cause", _app(_i(1), "(delay [(builtin addInteger) (con integer 1)])"))

    # --- application layout ---------------------------------------------------------
    long_args = " ".join(_i(10**15 + k) for k in range(8))
    add("long_spine", _fail_with(f"(lam f [f {long_args}])"))
    add(
        "nested_long_spine",
        _fail_with(
            "(lam f [f "
            + " ".join(
                f"[f {_i(10**12 + k)} {_i(10**12 - k)} (con bool True)]"
                for k in range(5)
            )
            + "])"
        ),
    )
    add(
        "app_head_app",
        _fail_with("(lam f (lam g [[f g] [g f] (force f) (delay g)]))"),
    )
    add(
        "builtin_partial",
        _app(_i(0), _app(_b("ifThenElse", 1), "(con bool False)", _i(1))),
    )
    add(
        "builtin_partial_long",
        _app(
            _i(0),
            _app(
                _b("chooseList", 2),
                "(con (list integer) [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17])",
                _bs("00" * 30),
            ),
        ),
    )

    # --- constr / case ------------------------------------------------------------------
    add(
        "constr_cause",
        _fail_with(
            "(constr 7 (con integer 1) [(builtin addInteger) (con integer 2)] (lam x x))"
        ),
    )
    add("constr_empty", _fail_with("(constr 0)"))
    add(
        "case_cause",
        _fail_with(
            "(lam s (case s (lam a a) (lam a (lam b [b a])) (delay (con integer 3))))"
        ),
    )
    add(
        "constr_long",
        _fail_with(
            "(constr 1 "
            + " ".join(f"(con bytestring #{k:02x}{'ab' * 12})" for k in range(6))
            + ")"
        ),
    )

    # --- constants ---------------------------------------------------------------------
    add("const_negative", _app(_i(-5), _i(-7)))
    add("const_big", _app(_i(-(10**40)), _i(1)))
    add("const_unit", _app("(con unit ())", "(con unit ())"))
    add("const_bool", _app("(con bool False)", "(con bool True)"))
    add("const_bytestring_empty", _app(_bs(""), _bs("")))
    add("const_bytestring_long", _app(_bs("de" * 60), _i(1)))
    add(
        "const_string_escapes",
        _app(
            '(con string "q\\"b\\\\ t\\t n\\n r\\r nul\\x00 del\\x7f so\\x0eH e\\x1b 1\\x01" )',
            _i(1),
        ),
    )
    add(
        "const_string_unicode",
        _app(
            '(con string "\\8704x \\233 \\160 \\8203 \\133 \\128512 \\160\\&9 \\1234\\&5")',
            _i(1),
        ),
    )
    add("const_list_integer", _app("(con (list integer) [1, -2, 3])", _i(1)))
    add("const_list_empty", _app("(con (list integer) [])", _i(1)))
    add("const_list_bool", _app("(con (list bool) [True, False])", _i(1)))
    add("const_list_unit", _app("(con (list unit) [(), ()])", _i(1)))
    add("const_list_string", _app('(con (list string) ["a", "b c"])', _i(1)))
    add("const_list_bytestring", _app("(con (list bytestring) [#00, #ff01])", _i(1)))
    add(
        "const_list_list",
        _app("(con (list (list integer)) [[1, 2], [], [3]])", _i(1)),
    )
    add(
        "const_list_pair",
        _app('(con (list (pair integer string)) [(1, "x"), (-2, "y")])', _i(1)),
    )
    add(
        "const_pair",
        _app(
            "(con (pair (list integer) (pair bool bytestring)) ([1, 2], (True, #aa)))",
            _i(1),
        ),
    )
    add(
        "const_list_long",
        _app(
            "(con (list bytestring) ["
            + ", ".join(f"#{k:02x}{'cd' * 10}" for k in range(8))
            + "])",
            _i(1),
        ),
    )
    add(
        "const_list_integer_long",
        _app(
            "(con (list integer) ["
            + ", ".join(str(10**10 + k) for k in range(12))
            + "])",
            _i(1),
        ),
    )
    add("const_data_integer", _app("(con data (I -3))", _i(1)))
    add("const_data_bytes", _app("(con data (B #0102))", _i(1)))
    add(
        "const_data_nested",
        _app(
            "(con data (Constr 0 [Map [(I 1, List [B #, I 2]), (B #ff, Constr 5 [])], "
            "List [List [List []]], I -1]))",
            _i(1),
        ),
    )
    add(
        "const_data_long",
        _app(
            "(con data (List ["
            + ", ".join(f"Constr {k} [I {10**9 + k}, B #{'ef' * 6}]" for k in range(6))
            + "]))",
            _i(1),
        ),
    )
    add("const_data_head", _fail_with("(con data (I 5))"))
    add("const_list_data", _app("(con (list data) [I 1, Constr 0 [B #aa]])", _i(1)))
    add(
        "const_list_pair_data",
        _app("(con (list (pair data data)) [(I 1, B #)])", _i(1)),
    )
    add(
        "const_bls_g1",
        _app("(con bls12_381_G1_element 0x" + "c0" + "00" * 47 + ")", _i(1)),
    )
    add(
        "const_bls_g2",
        _app("(con bls12_381_G2_element 0x" + "c0" + "00" * 95 + ")", _i(1)),
    )
    add(
        "const_mlresult",
        _app(
            _i(1),
            _app(
                _b("bls12_381_millerLoop"),
                _app(_b("bls12_381_G1_uncompress"), _bs("c0" + "00" * 47)),
                _app(_b("bls12_381_G2_uncompress"), _bs("c0" + "00" * 95)),
            ),
        ),
    )
    add(
        "const_value",
        _app("(con value [(#aa, [(#01, 5), (#02, -3)]), (#bb, [(#, 1)])])", _i(1)),
    )
    add("const_value_empty", _app("(con value [])", _i(1)))
    add("const_array", _app("(con (array integer) [1, 2, 3])", _i(1)))
    add("const_array_bytestring", _app("(con (array bytestring) [#01, #02])", _i(1)))
    # --- 'case' on built-in values (outOfBoundsErr shows the scrutinee) ----------------
    add("case_int_out_of_bounds", "(case (con integer 5) (con unit ()) (con unit ()))")
    add("case_int_negative", "(case (con integer -1) (con unit ()))")
    add("case_unit_two", "(case (con unit ()) (con unit ()) (con unit ()))")
    add(
        "case_list_three",
        "(case (con (list integer) [1, 2]) (lam x x) (lam x x) (lam x x))",
    )
    add("case_list_empty_one", "(case (con (list integer) []) (lam x x))")
    add(
        "case_pair_two",
        "(case (con (pair integer bool) (1, True)) (lam x x) (lam x x))",
    )
    add("case_string", '(case (con string "s") (con unit ()))')
    add("case_bytestring", "(case (con bytestring #00) (con unit ()))")
    add("case_array", "(case (con (array integer) [1]) (con unit ()))", version="1.2.0")
    add("case_data_no_data", "(case (con data (I 1)) (con unit ()))")
    add(
        "case_data_full_not_constr",
        "(case (con data (I 1)) (con unit ()))",
        version="1.2.0",
    )
    add(
        "case_data_full_out_of_bounds",
        "(case (con data (Constr 5 [I 1, B #ff])) (con unit ()))",
        version="1.2.0",
    )
    add(
        "case_list_long_out_of_bounds",
        "(case (con (list bytestring) ["
        + ", ".join(f"#{k:02x}{'ef' * 8}" for k in range(10))
        + "]) (lam x x) (lam x x) (lam x x))",
    )
    add(
        "trace_then_error",
        '(force [(force (builtin trace)) (con string "hello") (delay (error))])',
    )
    # --- nesting past the page width ------------------------------------------------
    deep = "(con integer 1)"
    for _ in range(45):
        deep = f"(delay {deep})"
    add("deep_delay", _app(_i(0), deep))
    deep = "(con integer 2)"
    for _ in range(30):
        deep = f"[f {deep} (con integer 3)]"
    add("deep_app", _fail_with(f"(lam f {deep})"))
    deep = "I 7"
    for k in range(25):
        deep = f"Constr {k} [{deep}, B #0102]"
    add("deep_data", _app(f"(con data ({deep}))", _i(1)))
    deep = "(con bytestring #ab)"
    for k in range(20):
        deep = (
            f"(case (constr {k} {deep}) (lam x x) {deep if k < 3 else '(con unit ())'})"
        )
    add("deep_case", _fail_with(f"(lam q {deep})"))
    add(
        "const_in_lambda",
        _fail_with("(lam x [x (con data (Map [])) (con (list data) [])])"),
    )
    return c


CASES = cases()
