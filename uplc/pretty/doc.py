"""A port of the parts of Haskell's ``prettyprinter`` 1.7.2 that Plutus error texts use.

Haskell: ``Prettyprinter.Internal`` (prettyprinter-1.7.2, the version the
cardano-node 11.2.4 build plan links). Ported are the ``Doc`` constructors,
the combinators below, ``group`` with ``changesUponFlattening``,
``layoutWadlerLeijen`` with the ``layoutSmart`` fitting predicate, and
``renderString``. ``Text.PrettyBy.Default.render`` (prettyprinter-configurable
1.36.0.0), which every Plutus ``Show`` instance built on ``Pretty`` uses, is
``renderString . layoutSmart defaultLayoutOptions`` (page width 80, ribbon
1.0): that is :func:`render`.

Two implementation choices keep this safe on attacker-sized documents:

* ``flatten`` is lazy, as in Haskell: a :class:`_Flat` node marks a document
  to be laid out flat, and the layout engine interprets it (``FlatAlt`` takes
  its second branch, ``Line`` fails, ``Union`` takes its first branch).
* Nothing recurses on the document's depth: the classification of
  ``changesUponFlattening`` and the layout engine use explicit stacks, and the
  layout engine is a pull-based token stream, so ``selectNicer`` only lays out
  as much of a branch as the fitting predicate reads (what Haskell's laziness
  gives).

Annotations and ``WithPageWidth`` are not ported (no Plutus error text uses
them).
"""

from __future__ import annotations

from collections import deque
from typing import Callable, Iterable, List, Optional, Sequence

__all__ = [
    "Doc",
    "EMPTY",
    "FAIL",
    "LINE",
    "align",
    "braces",
    "cat",
    "concat_with",
    "enclose_sep",
    "flat_alt",
    "group",
    "hang",
    "hardline",
    "hcat",
    "hsep",
    "line",
    "line_",
    "list_doc",
    "nest",
    "parens",
    "render",
    "sep",
    "softline",
    "space_cat",
    "text",
    "tupled",
    "vcat",
    "vsep",
]

# Doc kinds (``data Doc ann``, Internal.hs:139-200).
_FAIL = 0
_EMPTY = 1
_TEXT = 2  # Char and Text
_LINE = 3
_FLATALT = 4
_CAT = 5
_NEST = 6
_UNION = 7
_COLUMN = 8
_NESTING = 9
_FLAT = 10  # lazy ``flatten``: not a Haskell constructor


class Doc:
    """A ``Doc ann`` node. Build documents with the combinators of this module."""

    __slots__ = ("k", "a", "b")

    def __init__(self, k: int, a=None, b=None):
        self.k = k
        self.a = a
        self.b = b

    def __add__(self, other: "Doc") -> "Doc":
        """``(<>) = Cat``."""
        return Doc(_CAT, self, other)

    def __repr__(self) -> str:
        return f"Doc({self.k}, {self.a!r}, {self.b!r})"


FAIL = Doc(_FAIL)
EMPTY = Doc(_EMPTY)
LINE = Doc(_LINE)
_SPACE = Doc(_TEXT, " ", 1)


def text(s: str) -> Doc:
    """``pretty :: Text -> Doc`` (``vsep . map unsafeTextWithoutNewlines . T.splitOn "\\n"``).

    This is also ``fromString`` (the ``IsString`` instance), so a string literal
    in a Haskell ``Doc`` expression is :func:`text` here.
    """
    if "\n" not in s:
        return Doc(_TEXT, s, len(s)) if s else EMPTY
    return vsep([Doc(_TEXT, p, len(p)) if p else EMPTY for p in s.split("\n")])


def flat_alt(x: Doc, y: Doc) -> Doc:
    return Doc(_FLATALT, x, y)


#: ``line = FlatAlt Line (Char ' ')``.
line = flat_alt(LINE, _SPACE)
#: ``line' = FlatAlt Line mempty``.
line_ = flat_alt(LINE, EMPTY)
#: ``softline = Union (Char ' ') Line``.
softline = Doc(_UNION, _SPACE, LINE)
#: ``hardline = Line``.
hardline = LINE


def nest(i: int, x: Doc) -> Doc:
    """``nest 0 x = x; nest i x = Nest i x``."""
    return x if i == 0 else Doc(_NEST, x, i)


def column(f: Callable[[int], Doc]) -> Doc:
    return Doc(_COLUMN, f)


def nesting(f: Callable[[int], Doc]) -> Doc:
    return Doc(_NESTING, f)


def align(d: Doc) -> Doc:
    """``align d = column (\\k -> nesting (\\i -> nest (k - i) d))``."""
    return column(lambda k: nesting(lambda i: nest(k - i, d)))


def hang(i: int, d: Doc) -> Doc:
    """``hang i d = align (nest i d)``."""
    return align(nest(i, d))


def space_cat(x: Doc, y: Doc) -> Doc:
    """``x <+> y = x <> Char ' ' <> y``."""
    return Doc(_CAT, x, Doc(_CAT, _SPACE, y))


def concat_with(f: Callable[[Doc, Doc], Doc], ds: Sequence[Doc]) -> Doc:
    """``concatWith f ds``: ``mempty`` for no documents, else ``foldr1 f``."""
    if not ds:
        return EMPTY
    acc = ds[-1]
    for d in reversed(ds[:-1]):
        acc = f(d, acc)
    return acc


def hsep(ds: Sequence[Doc]) -> Doc:
    return concat_with(space_cat, ds)


def vsep(ds: Sequence[Doc]) -> Doc:
    """``vsep = concatWith (\\x y -> x <> line <> y)``."""
    return concat_with(lambda x, y: x + (line + y), ds)


def vcat(ds: Sequence[Doc]) -> Doc:
    """``vcat = concatWith (\\x y -> x <> line' <> y)``."""
    return concat_with(lambda x, y: x + (line_ + y), ds)


def hcat(ds: Sequence[Doc]) -> Doc:
    return concat_with(lambda x, y: x + y, ds)


def sep(ds: Sequence[Doc]) -> Doc:
    """``sep = group . vsep``."""
    return group(vsep(ds))


def cat(ds: Sequence[Doc]) -> Doc:
    """``cat = group . vcat``."""
    return group(vcat(ds))


def parens(d: Doc) -> Doc:
    return text("(") + d + text(")")


def braces(d: Doc) -> Doc:
    return text("{") + d + text("}")


def enclose_sep(l: Doc, r: Doc, s: Doc, ds: Sequence[Doc]) -> Doc:
    """``encloseSep l r s ds`` (Internal.hs:985-995)."""
    if not ds:
        return l + r
    if len(ds) == 1:
        return l + ds[0] + r
    parts = [l + ds[0]] + [s + d for d in ds[1:]]
    return cat(parts) + r


def list_doc(ds: Sequence[Doc]) -> Doc:
    """``list = group . encloseSep (flatAlt "[ " "[") (flatAlt " ]" "]") ", "``."""
    return group(
        enclose_sep(
            flat_alt(text("[ "), text("[")),
            flat_alt(text(" ]"), text("]")),
            text(", "),
            ds,
        )
    )


def tupled(ds: Sequence[Doc]) -> Doc:
    """``tupled = group . encloseSep (flatAlt "( " "(") (flatAlt " )" ")") ", "``."""
    return group(
        enclose_sep(
            flat_alt(text("( "), text("(")),
            flat_alt(text(" )"), text(")")),
            text(", "),
            ds,
        )
    )


# --- group / changesUponFlattening (Internal.hs:726-840) ------------------------------

_FLATTENED = 0
_ALREADY_FLAT = 1
_NEVER_FLAT = 2


def _changes_upon_flattening(doc: Doc) -> int:
    """The constructor of ``changesUponFlattening doc``, without recursion.

    ``Cat`` is ``NeverFlat`` if either side is, else ``Flattened`` if either side
    is, else ``AlreadyFlat``; ``Nest`` passes through. So the result is
    ``NeverFlat`` if a ``Line`` or ``Fail`` is reachable through ``Cat`` and
    ``Nest`` alone, else ``Flattened`` if a ``FlatAlt``, ``Union``, ``Column``,
    ``Nesting`` (or lazily flattened node) is, else ``AlreadyFlat``.
    """
    result = _ALREADY_FLAT
    stack = [doc]
    while stack:
        d = stack.pop()
        k = d.k
        if k == _CAT:
            stack.append(d.b)
            stack.append(d.a)
        elif k == _NEST:
            stack.append(d.a)
        elif k in (_LINE, _FAIL):
            return _NEVER_FLAT
        elif k in (_FLATALT, _UNION, _COLUMN, _NESTING, _FLAT):
            result = _FLATTENED
    return result


def _flatten(d: Doc) -> Doc:
    return d if d.k in (_EMPTY, _TEXT, _FLAT) else Doc(_FLAT, d)


def group(x: Doc) -> Doc:
    """``group`` (Internal.hs:726-735)."""
    k = x.k
    if k == _UNION:
        return x
    if k == _FLATALT:
        a, b = x.a, x.b
        c = _changes_upon_flattening(b)
        if c == _FLATTENED:
            return Doc(_UNION, _flatten(b), a)
        if c == _ALREADY_FLAT:
            return Doc(_UNION, b, a)
        return a
    c = _changes_upon_flattening(x)
    if c == _FLATTENED:
        return Doc(_UNION, _flatten(x), x)
    return x


# --- layout (layoutWadlerLeijen with layoutSmart's predicate, Internal.hs:2013-2160) ---

_PAGE_WIDTH = 80
_RIBBON = 1.0

_T_TEXT = 0
_T_LINE = 1
_T_FAIL = 2
_T_END = 3

_END = (_T_END, None)
_FAIL_TOKEN = (_T_FAIL, None)


def _remaining_width(
    line_length: int, ribbon: float, line_indent: int, column_: int
) -> int:
    """``remainingWidth`` (Internal.hs:1890-1897)."""
    ribbon_width = max(0, min(line_length, int(line_length * ribbon // 1)))
    return min(line_length - column_, line_indent + ribbon_width - column_)


class _Stream:
    """``best nl cc ds`` as a pull-based stream of ``SimpleDocStream`` tokens.

    The pipeline is an immutable linked list of ``(indent, doc, flat, rest)``
    cells, so a branch of a ``Union`` can be laid out ahead without disturbing
    the other. ``buf`` holds tokens already produced (by a fitting check) that
    have not been handed out yet; ``nl`` and ``cc`` always describe the state
    after the last *produced* token.
    """

    __slots__ = ("nl", "cc", "pipe", "buf", "failed")

    def __init__(self, nl: int, cc: int, pipe):
        self.nl = nl
        self.cc = cc
        self.pipe = pipe
        self.buf: deque = deque()
        self.failed = False

    def adopt(self, other: "_Stream", taken: list) -> None:
        self.nl, self.cc, self.pipe, self.failed = (
            other.nl,
            other.cc,
            other.pipe,
            other.failed,
        )
        buf = deque(taken)
        buf.extend(other.buf)
        self.buf = buf

    def next(self):
        if self.buf:
            return self.buf.popleft()
        return self._produce()

    def _produce(self):
        while True:
            if self.failed:
                return _FAIL_TOKEN
            pipe = self.pipe
            if pipe is None:
                return _END
            i, d, flat, rest = pipe
            k = d.k
            if k == _TEXT:
                self.pipe = rest
                self.cc += d.b
                return (_T_TEXT, d.a)
            if k == _CAT:
                self.pipe = (i, d.a, flat, (i, d.b, flat, rest))
            elif k == _EMPTY:
                self.pipe = rest
            elif k == _NEST:
                self.pipe = (i + d.b, d.a, flat, rest)
            elif k == _LINE:
                if flat:
                    self.failed = True
                    return _FAIL_TOKEN
                self.pipe = rest
                self.nl = i
                self.cc = i
                return (_T_LINE, i)
            elif k == _FLATALT:
                self.pipe = (i, d.b if flat else d.a, flat, rest)
            elif k == _UNION:
                if flat:
                    self.pipe = (i, d.a, True, rest)
                else:
                    self._select_nicer(i, d, rest)
                    if self.buf:
                        return self.buf.popleft()
            elif k == _COLUMN:
                self.pipe = (i, d.a(self.cc), flat, rest)
            elif k == _NESTING:
                self.pipe = (i, d.a(i), flat, rest)
            elif k == _FLAT:
                self.pipe = (i, d.a, True, rest)
            elif k == _FAIL:
                self.failed = True
                return _FAIL_TOKEN
            else:  # pragma: no cover
                raise TypeError(f"not a Doc kind: {k}")

    def _select_nicer(self, i: int, d: Doc, rest) -> None:
        """``selectNicer nl cc x' y'`` with ``layoutSmart``'s ``fits``."""
        nl, cc = self.nl, self.cc
        x = _Stream(nl, cc, (i, d.a, False, rest))
        y = _Stream(nl, cc, (i, d.b, False, rest))
        # initialIndentation y: only y's first token is needed.
        y_first = y.next()
        y_taken = [y_first]
        initial = y_first[1] if y_first[0] == _T_LINE else None
        min_nesting = min(initial, cc) if initial is not None else cc
        w = _remaining_width(_PAGE_WIDTH, _RIBBON, nl, cc)
        taken: list = []
        fits = False
        while True:
            if w < 0:
                break
            tok = x.next()
            taken.append(tok)
            kind = tok[0]
            if kind == _T_END:
                fits = True
                break
            if kind == _T_FAIL:
                break
            if kind == _T_TEXT:
                w -= len(tok[1])
            else:  # a line
                if min_nesting < tok[1]:
                    w = _PAGE_WIDTH - tok[1]
                else:
                    fits = True
                    break
        if fits:
            self.adopt(x, taken)
        else:
            self.adopt(y, y_taken)


def _layout_tokens(doc: Doc) -> Iterable:
    s = _Stream(0, 0, (0, doc, False, None))
    while True:
        tok = s.next()
        if tok[0] == _T_END:
            return
        yield tok


def render(doc: Doc) -> str:
    """``Text.PrettyBy.Default.render``: ``renderString . layoutSmart defaultLayoutOptions``.

    A line break's indentation is dropped when the next token is another line
    break or the end (``best``'s ``Line`` case, Internal.hs:2118-2124).
    ``SFail`` cannot reach the renderer for the documents Plutus builds (the
    whole document is never laid out flat); it raises if it does, as
    Haskell's ``renderString`` panics on it.
    """
    out: List[str] = []
    pending: Optional[int] = None
    for kind, val in _layout_tokens(doc):
        if kind == _T_TEXT:
            if pending is not None:
                out.append("\n" + " " * pending)
                pending = None
            out.append(val)
        elif kind == _T_LINE:
            if pending is not None:
                out.append("\n")
            pending = val
        else:
            raise ValueError("the document cannot be laid out (SFail)")
    if pending is not None:
        out.append("\n")
    return "".join(out)
