"""The "readable" pretty-printer of UPLC terms and constants, as plutus-core 1.71.0.0 has it.

Haskell sources ported (plutus 1.71.0.0 and prettyprinter-configurable 1.36.0.0):

* ``Text.Fixity`` / ``Text.Fixity.Internal``: fixities, render contexts and
  ``encloseIn`` (when a sub-document needs parentheses);
* ``Text.PrettyBy.Fixity``: ``infixDocM``, ``unitDocM``, ``encloseM``;
* ``PlutusCore.Pretty.Readable``: ``iterBinderPrettyM`` / ``iterLamAbsPrettyM``,
  ``iterAppDocM`` / ``iterAppPrettyM``, ``binderFixity``;
* ``Prettyprinter.Custom.(<?>)``;
* ``UntypedPlutusCore.Core.Instance.Pretty.Readable``: the ``Term`` instance
  (``viewLamAbs``, ``viewApp``, ``delay``/``force``/``constr``/``case``);
* ``PlutusCore.Pretty.PrettyConst``: constants (``ConstConfig``), including
  the spine rules for lists and pairs (via ``Show`` for lists of unit, Bool
  and Integer; ``list`` for Text; ``align . list`` for the rest), ``Data``
  and ``Value``;
* ``PlutusCore.DeBruijn.Internal`` / ``PlutusCore.Name.Unique``: how a
  variable prints (``prettyConfigPlcReadable`` shows uniques).

What the ledger prints is a ``Term NamedDeBruijn``: every name is the fake
name ``i`` (``fakeName``, DeBruijn/Internal.hs:133-134) and prints as
``i!<index>``; a binder's index is ``deBruijnInitIndex = 0``. That is
:data:`NAMED_DEBRUIJN`. :data:`UNIQUES` prints the ``Term Name`` the ``uplc``
executable reports (``<name>-<unique>`` with fresh uniques in binding
order), which is what the recorded Haskell goldens were taken from.

Nothing here recurses on the term's depth: terms and constants are printed by
generators driven from an explicit stack.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Callable

from ..ast import (
    AST,
    Apply,
    BoundStateDelay,
    BoundStateLambda,
    BuiltinArray,
    BuiltinBLS12381G1Element,
    BuiltinBLS12381G2Element,
    BuiltinBLS12381Mlresult,
    BuiltinBool,
    BuiltinByteString,
    BuiltinInteger,
    BuiltinList,
    BuiltinPair,
    BuiltinString,
    BuiltinUnit,
    BuiltinValue,
    Case,
    Constant,
    Constr,
    Error,
    Force,
    ForcedBuiltIn,
    PlutusByteString,
    PlutusConstr,
    PlutusData,
    PlutusInteger,
    PlutusList,
    PlutusMap,
    Program,
    Variable,
)
from .doc import (
    Doc,
    align,
    list_doc,
    nest,
    parens,
    sep,
    space_cat,
    text,
    tupled,
    vsep,
)

__all__ = [
    "BOT_CONTEXT",
    "JUXT_ARG_CONTEXT",
    "NAMED_DEBRUIJN",
    "UNIQUES",
    "pretty_term",
    "pretty_constant",
    "show_lit_char",
    "show_string",
    "is_print",
]

# --- Text.Fixity -------------------------------------------------------------------

_LEFT = 0  # LeftAssociative / ToTheLeft
_RIGHT = 1  # RightAssociative / ToTheRight
_NONASSOC = 2

#: Fixity = (associativity, precedence).
BOT_FIXITY = (_NONASSOC, -20.0)
JUXT_FIXITY = (_LEFT, 100.0)
UNIT_FIXITY = (_NONASSOC, 110.0)
TOP_FIXITY = (_NONASSOC, 120.0)
#: ``binderFixity = Fixity RightAssociative 1`` (Pretty/Readable.hs).
BINDER_FIXITY = (_RIGHT, 1.0)

#: RenderContext = (direction, fixity). ``botRenderContext = RenderContext ToTheRight botFixity``.
BOT_CONTEXT = (_RIGHT, BOT_FIXITY)


def enclose_in(ctx, inner, doc: Doc) -> Doc:
    """``encloseIn parens context fixity doc`` (Text/Fixity/Internal.hs)."""
    direction, (assoc_out, prec_out) = ctx
    assoc_inn, prec_inn = inner
    if prec_out < prec_inn:
        return doc
    if prec_out > prec_inn:
        return parens(doc)
    if assoc_out != assoc_inn:
        return parens(doc)
    if assoc_out == _LEFT and direction == _LEFT:
        return doc
    if assoc_out == _RIGHT and direction == _RIGHT:
        return doc
    return parens(doc)


def _qm(p: Doc, q: Doc) -> Doc:
    """``p <?> q = align . nest 2 $ sep [p, q]`` (Prettyprinter/Custom.hs)."""
    return align(nest(2, sep([p, q])))


def _iter_app_doc(ctx, fun: Doc, args: list) -> Doc:
    """``iterAppDocM``: ``fun`` alone, or ``fun <?> vsep args``, in ``juxtFixity``."""
    doc = fun if not args else _qm(fun, vsep(args))
    return enclose_in(ctx, JUXT_FIXITY, doc)


_ARG_CTX = (_RIGHT, JUXT_FIXITY)
#: ``juxtRenderContext = RenderContext ToTheRight juxtFixity`` (PlutusCore/Pretty/Extra.hs:52-53).
JUXT_ARG_CONTEXT = _ARG_CTX
_FUN_CTX = (_LEFT, JUXT_FIXITY)
_BIND_CTX = (_LEFT, BINDER_FIXITY)
_BODY_CTX = (_RIGHT, BINDER_FIXITY)

# --- Haskell Show for strings and characters (GHC.Show) -------------------------------------

_ASCII_TAB = [
    "NUL", "SOH", "STX", "ETX", "EOT", "ENQ", "ACK", "BEL",
    "BS", "HT", "LF", "VT", "FF", "CR", "SO", "SI",
    "DLE", "DC1", "DC2", "DC3", "DC4", "NAK", "SYN", "ETB",
    "CAN", "EM", "SUB", "ESC", "FS", "GS", "RS", "US",
    "SP",
]  # fmt: skip
_CHAR_ESC = {
    "\a": "\\a",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\v": "\\v",
}

#: Unicode general categories ``Data.Char.isPrint`` rejects (GHC's ``isPrint``:
#: not a separator of lines or paragraphs, a control, format, surrogate,
#: private-use or unassigned character).
_NON_PRINT = frozenset({"Zl", "Zp", "Cc", "Cf", "Cs", "Co", "Cn"})


def is_print(c: str) -> bool:
    """``Data.Char.isPrint``."""
    return unicodedata.category(c) not in _NON_PRINT


def show_lit_char(c: str, rest: str) -> str:
    """``showLitChar c rest`` (GHC.Show): ``rest`` is what follows, for ``protectEsc``."""
    o = ord(c)
    if o > 127:
        s = "\\" + str(o)
        return s + ("\\&" + rest if rest[:1].isdigit() and rest[:1].isascii() else rest)
    if c == "\x7f":
        return "\\DEL" + rest
    if c == "\\":
        return "\\\\" + rest
    if c >= " ":
        return c + rest
    if c in _CHAR_ESC:
        return _CHAR_ESC[c] + rest
    if c == "\x0e":
        return "\\SO" + ("\\&" + rest if rest[:1] == "H" else rest)
    return "\\" + _ASCII_TAB[o] + rest


def show_string(s: str) -> str:
    """``show :: String -> String``: ``'"' : showLitString s "\\""``.

    ``showLitString`` escapes ``"`` and runs ``showLitChar`` on the rest, right
    to left through the continuation (``protectEsc`` looks at what follows).
    """
    rest = '"'
    for c in reversed(s):
        rest = '\\"' + rest if c == '"' else show_lit_char(c, rest)
    return '"' + rest


def show_bytes_as_string(b: bytes) -> str:
    """``show`` of a ``ByteString`` (lazy or strict): the ``Char8`` string it unpacks to."""
    return show_string(b.decode("latin-1"))


def _escape_text(t: str) -> str:
    """The ``ConstConfig`` text escape (PrettyConst.hs): quotes, backslashes and non-printables."""
    rest = ""
    for c in reversed(t):
        if c == '"':
            rest = '\\"' + rest
        elif c == "\\":
            rest = "\\\\" + rest
        elif is_print(c):
            rest = c + rest
        else:
            rest = show_lit_char(c, rest)
    return rest


_CHUNK_DIGITS = 1000


def show_integer(n: int) -> str:
    """``show :: Integer -> String``, whatever ``sys.set_int_max_str_digits`` is.

    Haskell prints integers of any size. Python's ``str`` refuses past the
    host's digit limit, so large values are split by divide and conquer on
    powers of ten (each part well under the limit), without recursion.
    """
    if -(10**_CHUNK_DIGITS) < n < 10**_CHUNK_DIGITS:
        return str(n)
    sign = "-" if n < 0 else ""
    n = -n if n < 0 else n
    # Powers 10^(c * 2^k) up to the size of n.
    powers = [10**_CHUNK_DIGITS]
    while powers[-1] * powers[-1] <= n:
        powers.append(powers[-1] * powers[-1])
    # Frames: (value, level, pad); level -1 is a chunk below 10^c.
    out = []
    stack = [(n, len(powers) - 1, False)]
    while stack:
        v, k, pad = stack.pop()
        if k < 0:
            out.append(str(v).zfill(_CHUNK_DIGITS) if pad else str(v))
            continue
        hi, lo = divmod(v, powers[k])
        if hi == 0 and not pad:
            stack.append((lo, k - 1, False))
            continue
        # The low half is exactly c * 2^k digits.
        stack.append((lo, k - 1, True))
        stack.append((hi, k - 1, pad))
    return sign + "".join(out)


def _show_integer_list(xs) -> str:
    """``show @[Integer]``: ``[1,-2,3]`` (no spaces, no parens on negatives)."""
    return "[" + ",".join(show_integer(int(x)) for x in xs) + "]"


# --- names ----------------------------------------------------------------------------

_FREE = re.compile(r"free_(\d+)\Z")


class _NamedDeBruijn:
    """``PrettyBy config NamedDeBruijn`` with uniques shown: ``i!<index>``."""

    def __init__(self) -> None:
        self.scope: list = []

    def binder(self, name: str) -> str:
        self.scope.append(name)
        return "i!0"

    def leave(self) -> None:
        self.scope.pop()

    def var(self, name: str) -> str:
        scope = self.scope
        for k in range(len(scope) - 1, -1, -1):
            if scope[k] == name:
                return f"i!{len(scope) - k}"
        m = _FREE.match(name)
        return f"i!{m.group(1) if m else 0}"


class _Uniques:
    """``PrettyBy config Name`` with uniques shown, after ``unDeBruijnTerm``'s fresh uniques."""

    def __init__(self) -> None:
        self.scope: list = []
        self.next = 0

    def binder(self, name: str) -> str:
        u = self.next
        self.next += 1
        self.scope.append((name, u))
        return f"{_printed_name(name)}-{u}"

    def leave(self) -> None:
        self.scope.pop()

    def var(self, name: str) -> str:
        for n, u in reversed(self.scope):
            if n == name:
                return f"{_printed_name(n)}-{u}"
        return _printed_name(name)


def _printed_name(txt: str) -> str:
    """``toPrintedName`` (Name/Unique.hs:96-97): backquote names that need it."""
    if (
        txt
        and (txt[0].isalpha() or txt[0] == "_")
        and all(c.isalnum() or c in "_'" for c in txt[1:])
    ):
        return txt
    return "`" + txt + "`"


#: Name printers (factories).
NAMED_DEBRUIJN: Callable[[], object] = _NamedDeBruijn
UNIQUES: Callable[[], object] = _Uniques

# --- the driver -----------------------------------------------------------------------


def _run(gen):
    """Drive generators that ``yield`` sub-generators and receive their results."""
    stack = [gen]
    value = None
    while stack:
        try:
            sub = stack[-1].send(value)
        except StopIteration as stop:
            stack.pop()
            value = stop.value
            continue
        value = None
        stack.append(sub)
    return value


# --- constants (PlutusCore.Pretty.PrettyConst) -----------------------------------------------


def _hex(b: bytes) -> str:
    return b.hex()


def _is_show_list_elem(sample) -> bool:
    """Element types whose lists print via ``show @[a]`` (``PrettyAny``): unit, Bool, Integer."""
    return isinstance(sample, (BuiltinUnit, BuiltinBool, BuiltinInteger))


def _const_gen(c, ctx):
    """``prettyBy (ConstConfig ctx) c``."""
    if isinstance(c, BuiltinInteger):
        return text(show_integer(c.value))
    if isinstance(c, BuiltinByteString):
        return text("#" + _hex(c.value))
    if isinstance(c, BuiltinString):
        return text('"' + _escape_text(c.value) + '"')
    if isinstance(c, BuiltinUnit):
        return text("()")
    if isinstance(c, BuiltinBool):
        return text("True" if c.value else "False")
    if isinstance(c, PlutusData):
        return (yield _data_gen(c, ctx))
    if isinstance(c, (BuiltinList, BuiltinArray)):
        return (yield _list_gen(c.values, c.sample_value))
    if isinstance(c, BuiltinPair):
        x = yield _const_gen(c.l_value, BOT_CONTEXT)
        y = yield _const_gen(c.r_value, BOT_CONTEXT)
        return tupled([x, y])
    if isinstance(c, (BuiltinBLS12381G1Element, BuiltinBLS12381G2Element)):
        return text("0x" + c.value.compress().hex())
    if isinstance(c, BuiltinBLS12381Mlresult):
        return text("<opaque>")
    if isinstance(c, BuiltinValue):
        return (yield _value_gen(c))
    raise TypeError(f"not a constant: {type(c).__name__}")


def _list_gen(values, sample):
    """``prettyListBy @a (ConstConfig botRenderContext)`` for the element type of ``sample``."""
    if _is_show_list_elem(sample):
        if isinstance(sample, BuiltinInteger):
            return text(_show_integer_list(v.value for v in values))
        if isinstance(sample, BuiltinBool):
            return text(
                "[" + ",".join("True" if v.value else "False" for v in values) + "]"
            )
        return text("[" + ",".join("()" for _ in values) + "]")
    docs = []
    for v in values:
        docs.append((yield _const_gen(v, BOT_CONTEXT)))
    if isinstance(sample, BuiltinString):
        # nonDefaultPrettyListBy for Text: ``Prettyprinter.list`` without align.
        return list_doc(docs)
    return align(list_doc(docs))


def _value_gen(v: BuiltinValue):
    """``prettyBy config . Value.toList``: ``[(currency, [(token, quantity)])]``."""
    outer = []
    for currency, tokens in v.entries:
        inner = [
            tupled([text("#" + _hex(t)), text(show_integer(q))]) for t, q in tokens
        ]
        outer.append(tupled([text("#" + _hex(currency)), align(list_doc(inner))]))
    return align(list_doc(outer))
    yield  # pragma: no cover  (a generator for the driver)


def _data_gen(d, ctx):
    """``instance PrettyBy ConstConfig Data`` (PrettyConst.hs)."""
    if isinstance(d, PlutusConstr):
        fields = []
        for f in d.fields:
            fields.append((yield _data_gen(f, BOT_CONTEXT)))
        head = space_cat(text("Constr"), text(show_integer(d.constructor)))
        return _iter_app_doc(ctx, head, [align(list_doc(fields))])
    if isinstance(d, PlutusMap):
        pairs = []
        for k, val in d.value:
            kd = yield _data_gen(k, BOT_CONTEXT)
            vd = yield _data_gen(val, BOT_CONTEXT)
            pairs.append(tupled([kd, vd]))
        return _iter_app_doc(ctx, text("Map"), [align(list_doc(pairs))])
    if isinstance(d, PlutusList):
        items = []
        for x in d.value:
            items.append((yield _data_gen(x, BOT_CONTEXT)))
        return _iter_app_doc(ctx, text("List"), [align(list_doc(items))])
    if isinstance(d, PlutusInteger):
        return _iter_app_doc(ctx, space_cat(text("I"), text(show_integer(d.value))), [])
    if isinstance(d, PlutusByteString):
        return _iter_app_doc(ctx, space_cat(text("B"), text("#" + _hex(d.value))), [])
    raise TypeError(f"not Data: {type(d).__name__}")


def pretty_constant(c: Constant, ctx=BOT_CONTEXT) -> Doc:
    """The readable document of a constant's value (``prettyConst ctx``)."""
    return _run(_const_gen(c, ctx))


# --- terms (UntypedPlutusCore.Core.Instance.Pretty.Readable) ---------------------------------


def _forced(fun, forces: int) -> AST:
    """``force (... (force (builtin fun)))``."""
    t: AST = ForcedBuiltIn(fun, 0, [])
    for _ in range(forces):
        t = Force(t)
    return t


def _head_and_spine(t):
    """``viewApp``: the head of an iterated application and its arguments.

    uplc's discharge keeps a partial builtin application as one
    :class:`~uplc.ast.ForcedBuiltIn` (``dischargeCekValue (VBuiltin _ term _) =
    term``): its forces, then its arguments, as the machine built the term.
    """
    args = []
    while True:
        if isinstance(t, Apply):
            args.append(t.x)
            t = t.f
            continue
        if isinstance(t, ForcedBuiltIn) and (t.bound_arguments or t.applied_forces):
            args.extend(reversed(t.bound_arguments))
            t = _forced(t.builtin, t.applied_forces)
        break
    args.reverse()
    return t, args


def _builtin_name(fun) -> str:
    """``pretty fun = pretty $ lowerInitialChar $ show fun`` (Default/Builtins.hs:240)."""
    from ..ledger_api.versions import haskell_builtin_name

    name = haskell_builtin_name(fun)
    return name[:1].lower() + name[1:]


def _term_gen(t, ctx, names):
    if isinstance(t, Program):
        t = t.term
    if isinstance(t, Constant):
        return (yield _const_gen(t, ctx))
    if isinstance(t, Variable):
        return text(names.var(t.name))
    if isinstance(t, BoundStateLambda):
        if t.state:
            raise ValueError("discharge the term before printing it")
        binders = []
        n = 0
        while isinstance(t, BoundStateLambda):
            binders.append(text(names.binder(t.var_name)))
            n += 1
            t = t.term
        body = yield _term_gen(t, _BODY_CTX, names)
        for _ in range(n):
            names.leave()
        frame = space_cat(text("\\") + align(sep(binders)), text("->"))
        return enclose_in(ctx, BINDER_FIXITY, _qm(frame, body))
    if isinstance(t, ForcedBuiltIn):
        if not t.applied_forces and not t.bound_arguments:
            return enclose_in(ctx, UNIT_FIXITY, text(_builtin_name(t.builtin)))
        head, args = _head_and_spine(t)
        if not args:
            return (yield _term_gen(head, ctx, names))
        return (yield _app_gen(head, args, ctx, names))
    if isinstance(t, Apply):
        head, args = _head_and_spine(t)
        return (yield _app_gen(head, args, ctx, names))
    if isinstance(t, BoundStateDelay):
        if t.state:
            raise ValueError("discharge the term before printing it")
        arg = yield _term_gen(t.term, _ARG_CTX, names)
        return _iter_app_doc(ctx, text("delay"), [arg])
    if isinstance(t, Force):
        arg = yield _term_gen(t.term, _ARG_CTX, names)
        return _iter_app_doc(ctx, text("force"), [arg])
    if isinstance(t, Error):
        return enclose_in(ctx, UNIT_FIXITY, text("error"))
    if isinstance(t, Constr):
        fields = []
        for f in t.fields:
            fields.append((yield _term_gen(f, _ARG_CTX, names)))
        head = space_cat(text("constr"), text(str(t.tag)))
        return _iter_app_doc(ctx, head, [align(list_doc(fields))])
    if isinstance(t, Case):
        scrut = yield _term_gen(t.scrutinee, _ARG_CTX, names)
        branches = []
        for b in t.branches:
            branches.append((yield _term_gen(b, _ARG_CTX, names)))
        return _iter_app_doc(ctx, text("case"), [scrut, align(list_doc(branches))])
    raise TypeError(f"not a UPLC term: {type(t).__name__}")


def _app_gen(head, args, ctx, names):
    """``iterAppPrettyM``: the head to the left, the arguments to the right."""
    fun = yield _term_gen(head, _FUN_CTX, names)
    docs = []
    for a in args:
        docs.append((yield _term_gen(a, _ARG_CTX, names)))
    return _iter_app_doc(ctx, fun, docs)


def pretty_term(term: AST, names=None, ctx=BOT_CONTEXT) -> Doc:
    """``prettyBy (prettyConfigPlcReadable ...)`` of a term (the readable view).

    :param names: a name printer from :data:`NAMED_DEBRUIJN` (the default: what
        the ledger's ``Term NamedDeBruijn`` prints as) or :data:`UNIQUES`.
    """
    printer = (names or NAMED_DEBRUIJN)()
    return _run(_term_gen(term, ctx, printer))
