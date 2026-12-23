"""Programs that exercise costing fidelity, recorded against the Haskell ``uplc``.

``tests/golden/costing_1.71.0.0.golden.json`` holds what the plutus 1.71.0.0
release ``uplc`` gives for each case below, under each listed semantics
variant, in counting mode (``uplc evaluate -c``) or restricting mode
(``uplc evaluate -R cpu:mem``). Haskell prints the budget in both modes and
also when evaluation fails: the spent budget in counting mode, the remaining
budget in restricting mode. The recorder is ``record_costing.py``.

What the cases pin down (plutus-core 1.71.0.0):

* ``SatInt`` saturation (``Data.SatInt``): costs that overflow ``Int64``
  saturate at ``maxBound`` in the intermediate arithmetic of a costing
  function (``slope * size``), in the size measures that narrow with
  ``fromIntegral`` (``IntegerCostedLiterally``, ``NumBytesCostedAsNumWords``)
  and in the budget accumulator, and a later spend cannot bring them back.
* Element-by-element spending of a builtin's ``ExBudgetStream`` and the
  ``defaultSlippage`` of 200 machine steps (``restricting`` mode reports how
  much was left at the point of failure).
* Pair costing: ``instance ExMemoryUsage (a, b)`` is ``maxBound``; no builtin
  that takes a pair has a size-dependent cost, so these programs cost the same
  whatever the pair measures, and they would saturate if one did.
* Values that are not constants (``constr``, lambdas, delays) measure 1.
* Multi-element size streams (``Data`` nodes, list chunks of 100, ``Text``
  chunks of 100) through ``scaleLinearly``, ``scaleQuadratically``,
  ``addCostStream`` and ``minCostStream``.
"""

import sys

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)

MAX = 2**63 - 1
COUNTING = "counting"
RESTRICTING = "restricting"
LEDGER_BUDGET = (10_000_000_000, 14_000_000)


def term(f, *args, forces=0):
    t = f"(builtin {f})"
    for _ in range(forces):
        t = f"(force {t})"
    for a in args:
        t = f"[{t} {a}]"
    return t


def prog(t, version="1.1.0"):
    return f"(program {version} {t})"


def ints(xs):
    return "(con (list integer) [" + ", ".join(str(x) for x in xs) + "])"


def _data_constr(n_fields: int, leaf: str = "I 1") -> str:
    return "Constr 0 [" + ", ".join([leaf] * n_fields) + "]"


def _nested_identity(depth: int) -> str:
    t = "(con integer 1)"
    for _ in range(depth):
        t = f"[(lam x x) {t}]"
    return t


def _value_data(policies: int, tokens: int) -> str:
    entries = []
    for p in range(policies):
        toks = ", ".join(f"(B #{t + 1:02x}, I {t + 1})" for t in range(tokens))
        entries.append(f"(B #{p + 1:056x}, Map [{toks}])")
    return "Map [" + ", ".join(entries) + "]"


def cases() -> dict:
    """``name -> {"program", "variants", "mode", "budget"?}``."""
    c: dict = {}

    def add(name, program, variants="AG", mode=COUNTING, budget=None):
        assert name not in c, name
        c[name] = {"program": program, "variants": variants, "mode": mode}
        if budget is not None:
            c[name]["budget"] = list(budget)

    xs = ints([1, 2, 3])
    # --- Saturation --------------------------------------------------------------
    # dropList's CPU is linear in IntegerCostedLiterally: 1957 * 10^16 overflows.
    for n, label in (
        (10**16, "1e16"),
        (MAX, "maxbound"),
        (MAX + 1, "maxbound_plus_1"),
        (2**64, "2p64"),
        (-(2**70), "neg_2p70"),
        (4_712_000_000_000_000, "just_below_overflow"),
    ):
        add(
            f"droplist_sat_{label}",
            prog(term("dropList", f"(con integer {n})", xs, forces=1)),
        )
    sat = term("dropList", f"(con integer {10**16})", xs, forces=1)
    add(
        "droplist_sat_then_more_work",
        prog(
            term(
                "addInteger",
                term("lengthOfArray", term("listToArray", sat, forces=1), forces=1),
                "(con integer 1)",
            )
        ),
    )
    add("droplist_sat_ledger_budget", prog(sat), mode=RESTRICTING, budget=LEDGER_BUDGET)
    add("droplist_sat_maxbound_budget", prog(sat), mode=RESTRICTING, budget=(MAX, MAX))
    # Sizes that narrow with fromIntegral; both builtins then fail on the size.
    big = f"(con integer {2**70})"
    add("replicatebyte_sat", prog(term("replicateByte", big, "(con integer 0)")))
    add(
        "replicatebyte_sat_ledger_budget",
        prog(term("replicateByte", big, "(con integer 0)")),
        mode=RESTRICTING,
        budget=LEDGER_BUDGET,
    )
    add(
        "integertobytestring_width_sat",
        prog(term("integerToByteString", "(con bool True)", big, "(con integer 0)")),
    )
    add(
        "integertobytestring_width_3",
        prog(
            term(
                "integerToByteString",
                "(con bool True)",
                "(con integer 3)",
                "(con integer 255)",
            )
        ),
    )
    add(
        "integertobytestring_width_0",
        prog(
            term(
                "integerToByteString",
                "(con bool False)",
                "(con integer 0)",
                f"(con integer {2**200})",
            )
        ),
    )
    add(
        "integertobytestring_width_neg",
        prog(
            term(
                "integerToByteString",
                "(con bool True)",
                "(con integer -17)",
                "(con integer 1)",
            )
        ),
    )
    # IntegerCostedLiterally shift amounts (A-C); Int in D-G (fails to unlift).
    for f in ("shiftByteString", "rotateByteString"):
        add(
            f"{f.lower()}_huge",
            prog(term(f, "(con bytestring #ff00ff)", big)),
            variants="ACDG",
        )

    # --- Spending, slippage and restricting mode ------------------------------
    add_one_two = prog(term("addInteger", "(con integer 1)", "(con integer 2)"))
    for label, budget in (
        ("exact", (181308, 602)),
        ("cpu_short", (181307, 602)),
        ("mem_short", (181308, 601)),
    ):
        add(
            f"addinteger_{label}",
            add_one_two,
            variants="G",
            mode=RESTRICTING,
            budget=budget,
        )
    deep = prog(_nested_identity(150))
    add("deep_identity_counting", deep, variants="G")
    for cpu in (16100, 3_000_000, 3_200_000, 7_000_000):
        add(
            f"deep_identity_restricting_{cpu}",
            deep,
            variants="G",
            mode=RESTRICTING,
            budget=(cpu, 14_000_000),
        )
    err = prog("[(lam x [(lam y (error)) x]) (con integer 1)]")
    add("error_after_steps_counting", err, variants="G")
    add(
        "error_after_steps_restricting",
        err,
        variants="G",
        mode=RESTRICTING,
        budget=LEDGER_BUDGET,
    )
    builtin_fail = prog(
        term(
            "addInteger",
            term("divideInteger", "(con integer 1)", "(con integer 0)"),
            "(con integer 1)",
        )
    )
    add("builtin_failure_counting", builtin_fail, variants="G")
    add(
        "builtin_failure_restricting",
        builtin_fail,
        variants="G",
        mode=RESTRICTING,
        budget=LEDGER_BUDGET,
    )
    # A budget below the startup cost (100 CPU, 100 memory): runCekDeBruijn
    # spends BStartup inside runCekM, so evaluation fails with the remaining
    # budget negative.
    for label, budget in (
        ("zero", (0, 0)),
        ("half", (50, 50)),
        ("cpu_short", (99, 1000)),
        ("mem_short", (1000, 99)),
        ("exact", (100, 100)),
    ):
        add(
            f"startup_budget_{label}",
            prog("(con integer 1)"),
            mode=RESTRICTING,
            budget=budget,
        )

    # --- Pairs -----------------------------------------------------------------
    pair = '(con (pair integer (pair bool string)) (1, (True, "x")))'
    add(
        "pair_fst_snd",
        prog(term("fstPair", term("sndPair", pair, forces=2), forces=2)),
    )
    plist = "(con (list (pair integer integer)) [(1, 2), (3, 4), (5, 6)])"
    add(
        "pair_list_ops",
        prog(
            term(
                "headList",
                term(
                    "tailList",
                    term(
                        "mkCons", "(con (pair integer integer) (7, 8))", plist, forces=1
                    ),
                    forces=1,
                ),
                forces=1,
            )
        ),
    )
    add(
        "pair_chooselist",
        prog(term("chooseList", plist, "(con integer 0)", "(con integer 1)", forces=2)),
    )
    add("pair_droplist", prog(term("dropList", "(con integer 1)", plist, forces=1)))
    add(
        "pair_array",
        prog(
            term(
                "indexArray",
                term("listToArray", plist, forces=1),
                "(con integer 1)",
                forces=1,
            )
        ),
    )
    add(
        "pair_array_length",
        prog(term("lengthOfArray", term("listToArray", plist, forces=1), forces=1)),
    )
    add("pair_trace", prog(term("trace", '(con string "p")', pair, forces=1)))
    add(
        "pair_ifthenelse",
        prog(term("ifThenElse", "(con bool False)", pair, pair, forces=1)),
    )
    add(
        "pair_case",
        prog(
            "(case (con (pair integer integer) (1, 2)) (lam a (lam b "
            + term("addInteger", "a", "b")
            + ")))"
        ),
    )
    add(
        "pair_mkpairdata",
        prog(term("mkPairData", "(con data (I 1))", "(con data (B #00))")),
    )
    add(
        "pair_unconstrdata",
        prog(
            term(
                "sndPair",
                term("unConstrData", "(con data (Constr 3 [I 1, B #00]))"),
                forces=2,
            )
        ),
    )
    add(
        "pair_unmapdata_head",
        prog(
            term(
                "headList",
                term("unMapData", "(con data (Map [(I 1, I 2), (I 3, I 4)]))"),
                forces=1,
            )
        ),
    )

    # --- Values that are not constants -----------------------------------------
    add("trace_constr", prog(term("trace", '(con string "a")', "(constr 0)", forces=1)))
    add("trace_lambda", prog(term("trace", '(con string "a")', "(lam x x)", forces=1)))
    add(
        "ifthenelse_constr",
        prog(
            term(
                "ifThenElse",
                "(con bool True)",
                "(constr 0)",
                "(constr 1 (con integer 1))",
                forces=1,
            )
        ),
    )
    add(
        "chooseunit_delay",
        prog(term("chooseUnit", "(con unit ())", "(delay (con integer 1))", forces=1)),
    )

    # --- Multi-element size streams --------------------------------------------
    for a, b in ((300, 50), (50, 300), (120, 120)):
        add(
            f"equalsdata_{a}_{b}",
            prog(
                term(
                    "equalsData",
                    f"(con data ({_data_constr(a)}))",
                    f"(con data ({_data_constr(b, 'B #00112233445566778899')}))",
                )
            ),
        )
    for n in (0, 99, 100, 101, 250):
        add(
            f"listtoarray_{n}",
            prog(
                term(
                    "lengthOfArray",
                    term("listToArray", ints(range(n)), forces=1),
                    forces=1,
                )
            ),
        )
    for n in (100, 101, 250):
        s = "é" * (n // 2) + "a" * (n - n // 2)
        add(
            f"appendstring_{n}",
            prog(
                term(
                    "appendString",
                    f'(con string "{s}")',
                    f'(con string "{s[:n // 3]}")',
                )
            ),
            variants="ACDG",
        )
        add(
            f"equalsstring_{n}",
            prog(term("equalsString", f'(con string "{s}")', f'(con string "{s}")')),
            variants="ACDG",
        )
    add(
        "serialisedata_big",
        prog(
            term(
                "serialiseData",
                f"(con data ({_data_constr(150, 'Map [(I 1, B #00)]')}))",
            )
        ),
    )
    add(
        "unvaluedata_nested",
        prog(term("unValueData", f"(con data ({_value_data(3, 7)}))")),
        variants="G",
    )
    add(
        "expmod_penalty",
        prog(
            term(
                "expModInteger",
                f"(con integer {2**200 + 5})",
                "(con integer 3)",
                "(con integer 7)",
            )
        ),
    )
    add(
        "expmod_no_penalty",
        prog(
            term(
                "expModInteger", "(con integer 5)", "(con integer 3)", "(con integer 7)"
            )
        ),
    )
    for name, x, y in (
        ("big_by_small", 10**300, 10**100),
        ("small_by_big", 10**100, 10**300),
    ):
        for f in ("divideInteger", "modInteger", "quotientInteger", "remainderInteger"):
            add(
                f"{f.lower()}_{name}",
                prog(term(f, f"(con integer {x})", f"(con integer {y})")),
                variants="ABCDEG",
            )
    return c
