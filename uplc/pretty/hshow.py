"""GHC's derived ``Show``, for the error values the ledger exposes with ``show``.

The rules (Haskell 2010 report, section 11.4, and ``GHC.Show``):

* ``showsPrec d (C a1 ... an)`` is ``C`` followed by each argument at
  precedence 11, the whole in parentheses when ``d >= 11`` and ``n > 0``;
* a record constructor ``C {f1 = v1, ...}`` shows each field value at
  precedence 0 and is parenthesised when ``d >= 11``;
* a negative number is parenthesised when ``d > 6``;
* ``String`` and ``ByteString`` (``Char8`` unpacked) show as a string literal
  (:func:`uplc.pretty.readable.show_string`);
* a ``newtype`` that derives ``Show`` via ``newtype`` shows as its content.

Every function takes the precedence ``d`` and returns the text.
"""

from __future__ import annotations

from typing import Iterable, Tuple

from .readable import show_string

__all__ = ["con", "record", "show_int", "show_string", "show_bytes"]


def show_int(n: int, d: int = 0) -> str:
    """``showsPrec d (n :: Integer)``: ``(-5)`` at precedence above 6."""
    return f"({n})" if n < 0 and d > 6 else str(n)


def show_bytes(b: bytes, d: int = 0) -> str:
    """``show`` of a (lazy or strict) ``ByteString``: its ``Char8`` string literal."""
    return show_string(b.decode("latin-1"))


def con(name: str, args: Iterable[str], d: int = 0) -> str:
    """A constructor application; ``args`` are already shown at precedence 11."""
    args = list(args)
    if not args:
        return name
    s = name + " " + " ".join(args)
    return f"({s})" if d >= 11 else s


def record(name: str, fields: Iterable[Tuple[str, str]], d: int = 0) -> str:
    """A record constructor; field values are already shown at precedence 0."""
    s = name + " {" + ", ".join(f"{f} = {v}" for f, v in fields) + "}"
    return f"({s})" if d >= 11 else s
