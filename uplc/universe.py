"""The default universe of built-in Plutus types (``DefaultUni``) and its tag encoding.

Ported from SteelSwap/vibe-node (#183,
packages/vibe-cardano/src/vibe/cardano/plutus/core/universe.py@0bd9fdc);
released under the MIT licence by the copyright holder for inclusion in uplc.

Haskell (plutus-core 1.71.0.0): ``PlutusCore.Default.Universe``
(``DefaultUni``, ``defaultUniSize``, ``encodeUni`` and ``withDecodedUni``)
and the kind-checked decoding in ``Universe.Core`` (``decodeKindedUni``,
``peelUniTag``, ``checkStar``, ``withApplicable``).

A built-in type is either one of the thirteen atomic :class:`DefaultUni` tags or
a type application :class:`UniApply`. In flat a type is a list of 4-bit tags in
prefix order: ``encodeUni (DefaultUniApply f a) = 7 : encodeUni f ++ encodeUni a``.

Kinds. ``ProtoList`` and ``ProtoArray`` have kind ``* -> *`` and ``ProtoPair``
has kind ``* -> * -> *``; every other atom has kind ``*``. Every built-in type
constructor takes arguments of kind ``*``, so a kind is fully described by its
*arity* (the number of ``*`` arguments still missing): 0 is ``*``. Haskell does
this check with ``Typeable`` kind representations in ``withApplicable``;
:func:`kind_arity` is the same check written down for this closed universe.

The tag list is attacker-controlled (a script picks it), so everything here is
iterative: a type nested hundreds of thousands deep must not raise a Python
``RecursionError``.

The bridge to uplc's constant classes (:func:`sample_constant`,
:func:`constant_uni`) lives here too: uplc carries a constant's type as a
"sample" constant of that type.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

__all__ = [
    "APPLY_TAG",
    "CONSTANT_TAG_WIDTH",
    "DefaultUni",
    "Uni",
    "UniApply",
    "atom_by_name",
    "constant_uni",
    "decode_kinded_uni",
    "default_uni_size",
    "display_uni",
    "encode_uni",
    "kind_arity",
    "pretty_uni",
    "sample_constant",
    "uni_array",
    "uni_list",
    "uni_pair",
]

#: ``constantWidth = 4`` (PlutusCore/FlatInstances.hs): type tags are 4 bits.
CONSTANT_TAG_WIDTH = 4


class DefaultUni(IntEnum):
    """The atomic ``DefaultUni`` constructors, valued by their ``encodeUni`` tag.

    Tag 7 is ``DefaultUniApply`` and is represented by :class:`UniApply`.
    """

    Integer = 0
    ByteString = 1
    String = 2
    Unit = 3
    Bool = 4
    ProtoList = 5
    ProtoPair = 6
    Data = 8
    BLS12_381_G1_Element = 9
    BLS12_381_G2_Element = 10
    BLS12_381_MlResult = 11
    ProtoArray = 12
    Value = 13


#: The ``DefaultUniApply`` tag.
APPLY_TAG = 7

_ATOM_BY_TAG = {u.value: u for u in DefaultUni}

#: Arity of each atom's kind: ``* -> *`` for list and array, ``* -> * -> *`` for pair.
_ATOM_ARITY = {u: 0 for u in DefaultUni}
_ATOM_ARITY.update(
    {DefaultUni.ProtoList: 1, DefaultUni.ProtoArray: 1, DefaultUni.ProtoPair: 2}
)


@dataclass(frozen=True, eq=False, repr=False)
class UniApply:
    """``DefaultUniApply uniF uniA``: a built-in type constructor applied to an argument.

    Only well-kinded applications are ever built by the decoders here; the
    patterns Haskell names are ``DefaultUniList a`` = ``Apply ProtoList a``,
    ``DefaultUniArray a`` = ``Apply ProtoArray a`` and ``DefaultUniPair a b`` =
    ``Apply (Apply ProtoPair a) b``.
    """

    __slots__ = ("fun", "arg")

    fun: "Uni"
    arg: "Uni"

    # A type can be nested as deeply as a script's size allows (5 bits a
    # level), so equality, hashing and repr go through the iterative tag list
    # instead of the dataclass's recursive defaults. The tag list determines
    # the type uniquely.
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, UniApply):
            return NotImplemented
        return self is other or encode_uni(self) == encode_uni(other)

    def __hash__(self) -> int:
        return hash(tuple(encode_uni(self)))

    def __repr__(self) -> str:
        return f"UniApply(tags={encode_uni(self)})"


#: A built-in type of the default universe.
Uni = DefaultUni | UniApply


def uni_list(elem: Uni) -> UniApply:
    """``DefaultUniList elem``."""
    return UniApply(DefaultUni.ProtoList, elem)


def uni_array(elem: Uni) -> UniApply:
    """``DefaultUniArray elem``."""
    return UniApply(DefaultUni.ProtoArray, elem)


def uni_pair(a: Uni, b: Uni) -> UniApply:
    """``DefaultUniPair a b``."""
    return UniApply(UniApply(DefaultUni.ProtoPair, a), b)


def kind_arity(uni: Uni) -> int:
    """The arity of ``uni``'s kind (0 for ``*``); assumes ``uni`` is well kinded."""
    applied = 0
    while isinstance(uni, UniApply):
        applied += 1
        uni = uni.fun
    return _ATOM_ARITY[uni] - applied


def encode_uni(uni: Uni) -> list[int]:
    """``encodeUni``: the prefix-order tag list of a type. Iterative."""
    tags: list[int] = []
    stack: list[Uni] = [uni]
    while stack:
        u = stack.pop()
        if isinstance(u, UniApply):
            tags.append(APPLY_TAG)
            stack.append(u.arg)
            stack.append(u.fun)
        else:
            tags.append(u.value)
    return tags


def default_uni_size(uni: Uni) -> int:
    """``defaultUniSize``: 1 per atom, ``size f + size a + 1`` per application.

    That is exactly the length of ``encodeUni uni``. ``deserialiseScript``'s
    ``checkConstant`` bounds it by ``mbHeader``
    (:func:`uplc.ledger_api.versions.max_bounds_by_pv`).
    """
    size = 0
    stack: list[Uni] = [uni]
    while stack:
        u = stack.pop()
        size += 1
        if isinstance(u, UniApply):
            stack.append(u.arg)
            stack.append(u.fun)
    return size


def decode_kinded_uni(tags: list[int]) -> tuple[Uni, int] | None:
    """``decodeKindedUni``: a well-kinded type and its kind arity, or ``None``.

    Haskell (``Universe.Core.decodeKindedUni`` with
    ``PlutusCore.Default.Universe.withDecodedUni``): peel tags in prefix order;
    tag 7 decodes a function type then an argument type and requires
    ``withApplicable`` to succeed (the function's kind is ``a -> b`` and the
    argument has kind ``a``, here always ``*``); an unknown tag, a missing tag,
    a kind mismatch, or **any tag left over** gives ``None``. The kind is not
    required to be ``*`` here; ``checkStar`` is the caller's job.

    Iterative: ``pending`` holds the application nodes still waiting for
    their function or argument.
    """
    pos = 0
    n = len(tags)
    # One entry per application still being decoded: ``None`` while its
    # function type is being decoded, then ``(function type, its arity)``
    # while its argument type is.
    pending: list[tuple[Uni, int] | None] = []
    while True:
        if pos >= n:
            return None  # peelUniTag on an empty list fails
        tag = tags[pos]
        pos += 1
        if tag == APPLY_TAG:
            pending.append(None)
            continue
        atom = _ATOM_BY_TAG.get(tag)
        if atom is None:
            return None  # `_ -> empty`
        result: Uni = atom
        arity = _ATOM_ARITY[atom]
        # Unwind: feed the finished type to the innermost pending application.
        while pending:
            frame = pending[-1]
            if frame is None:
                pending[-1] = (result, arity)
                break
            pending.pop()
            fun, fun_arity = frame
            # withApplicable: the function must still expect an argument and
            # the argument must have kind * (every domain here is *).
            if fun_arity < 1 or arity != 0:
                return None
            result = UniApply(fun, result)
            arity = fun_arity - 1
        else:
            if pos != n:
                return None  # `(x, []) <- runDecodeUniM ...`: no tags may remain
            return result, arity


_ATOM_NAMES = {
    DefaultUni.Integer: "integer",
    DefaultUni.ByteString: "bytestring",
    DefaultUni.String: "string",
    DefaultUni.Unit: "unit",
    DefaultUni.Bool: "bool",
    DefaultUni.ProtoList: "list",
    DefaultUni.ProtoPair: "pair",
    DefaultUni.ProtoArray: "array",
    DefaultUni.Data: "data",
    DefaultUni.BLS12_381_G1_Element: "bls12_381_G1_element",
    DefaultUni.BLS12_381_G2_Element: "bls12_381_G2_element",
    DefaultUni.BLS12_381_MlResult: "bls12_381_mlresult",
    DefaultUni.Value: "value",
}


def atom_by_name(name: str) -> DefaultUni | None:
    """The atomic type with textual name ``name`` (``defaultUni``, PlutusCore/Parser/Type.hs)."""
    for atom, atom_name in _ATOM_NAMES.items():
        if atom_name == name:
            return atom
    return None


def pretty_uni(uni: Uni) -> str:
    """Render a type as the textual syntax does: ``integer``, ``(list integer)``, ``(pair a b)``.

    Diagnostic support only; it recurses on nesting, so it is not for
    attacker-controlled depth.
    """
    if isinstance(uni, UniApply):
        head = uni
        args: list[Uni] = []
        while isinstance(head, UniApply):
            args.append(head.arg)
            head = head.fun
        args.reverse()
        return "(" + " ".join([_ATOM_NAMES[head], *(pretty_uni(a) for a in args)]) + ")"
    return _ATOM_NAMES[uni]


def display_uni(uni: Uni) -> str:
    """``displayBy botRenderContext (SomeTypeIn uni)``: ``list (pair integer data)``.

    ``instance PrettyBy RenderContext (DefaultUni a)`` (Default/Universe.hs:337-352):
    an application is ``uniF `juxtPrettyM` uniA``, juxtaposition in the
    left-associative ``juxtFixity``, so the function side needs no parentheses
    and an applied argument does. The typing error texts of builtins quote
    this (``typeMismatchError``, Builtin/KnownType.hs:284-295). Iterative.
    """
    out: list[str] = []
    # Frames: (uni, is the argument of an application).
    stack: list = [(uni, False)]
    while stack:
        u = stack.pop()
        if isinstance(u, str):
            out.append(u)
            continue
        u, is_arg = u
        if isinstance(u, UniApply):
            if is_arg:
                stack.append(")")
            stack.append((u.arg, True))
            stack.append(" ")
            stack.append((u.fun, False))
            if is_arg:
                stack.append("(")
        else:
            out.append(_ATOM_NAMES[u])
    return "".join(out)


# --- the bridge to uplc's constant classes -------------------------------------------


def sample_constant(uni: Uni):
    """A uplc constant of type ``uni`` (``uni`` must have kind ``*``).

    uplc's :class:`~uplc.ast.BuiltinList` and :class:`~uplc.ast.BuiltinArray`
    carry their element type as a sample element, so an empty list of type
    ``uni`` needs one. Built bottom-up with an explicit stack.
    """
    from . import ast

    # Post-order over the type: frames are (uni, children_done).
    out: list = []
    stack: list[tuple[Uni, bool]] = [(uni, False)]
    while stack:
        u, done = stack.pop()
        if isinstance(u, UniApply):
            fun = u.fun
            if isinstance(fun, UniApply):  # (pair a b)
                if not done:
                    stack.append((u, True))
                    stack.append((u.arg, False))
                    stack.append((fun.arg, False))
                    continue
                r = out.pop()
                l = out.pop()
                out.append(ast.BuiltinPair(l, r))
                continue
            if not done:
                stack.append((u, True))
                stack.append((u.arg, False))
                continue
            elem = out.pop()
            if fun is DefaultUni.ProtoArray:
                out.append(ast.BuiltinArray([], elem))
            else:
                out.append(ast.BuiltinList([], elem))
            continue
        out.append(_sample_atom(u))
    return out.pop()


def _sample_atom(u: DefaultUni):
    from . import ast

    if u is DefaultUni.Integer:
        return ast.BuiltinInteger(0)
    if u is DefaultUni.ByteString:
        return ast.BuiltinByteString(b"")
    if u is DefaultUni.String:
        return ast.BuiltinString("")
    if u is DefaultUni.Unit:
        return ast.BuiltinUnit()
    if u is DefaultUni.Bool:
        return ast.BuiltinBool(False)
    if u is DefaultUni.Data:
        return ast.PlutusInteger(0)
    if u is DefaultUni.Value:
        return ast.BuiltinValue(())
    if u is DefaultUni.BLS12_381_G1_Element:
        return ast.BuiltinBLS12381G1Element(ast.BlstP1Element())
    if u is DefaultUni.BLS12_381_G2_Element:
        return ast.BuiltinBLS12381G2Element(ast.BlstP2Element())
    if u is DefaultUni.BLS12_381_MlResult:
        return ast.BuiltinBLS12381Mlresult(ast.BlstFP12Element())
    raise ValueError(f"type {u.name} does not have kind *")


def constant_uni(c) -> Uni:
    """The built-in type of a uplc constant (the inverse of :func:`sample_constant`).

    Iterative over nested lists, arrays and pairs.
    """
    from . import ast

    # Post-order: frames are (constant, children_done).
    out: list[Uni] = []
    stack: list[tuple[object, bool]] = [(c, False)]
    while stack:
        x, done = stack.pop()
        if isinstance(x, ast.BuiltinPair):
            if not done:
                stack.append((x, True))
                stack.append((x.r_value, False))
                stack.append((x.l_value, False))
                continue
            b = out.pop()
            a = out.pop()
            out.append(uni_pair(a, b))
        elif isinstance(x, (ast.BuiltinList, ast.BuiltinArray)):
            if not done:
                stack.append((x, True))
                stack.append((x.sample_value, False))
                continue
            elem = out.pop()
            if isinstance(x, ast.BuiltinArray):
                out.append(uni_array(elem))
            else:
                out.append(uni_list(elem))
        elif isinstance(x, ast.PlutusData):
            out.append(DefaultUni.Data)
        elif isinstance(x, ast.BuiltinInteger):
            out.append(DefaultUni.Integer)
        elif isinstance(x, ast.BuiltinByteString):
            out.append(DefaultUni.ByteString)
        elif isinstance(x, ast.BuiltinString):
            out.append(DefaultUni.String)
        elif isinstance(x, ast.BuiltinUnit):
            out.append(DefaultUni.Unit)
        elif isinstance(x, ast.BuiltinBool):
            out.append(DefaultUni.Bool)
        elif isinstance(x, ast.BuiltinValue):
            out.append(DefaultUni.Value)
        elif isinstance(x, ast.BuiltinBLS12381G1Element):
            out.append(DefaultUni.BLS12_381_G1_Element)
        elif isinstance(x, ast.BuiltinBLS12381G2Element):
            out.append(DefaultUni.BLS12_381_G2_Element)
        elif isinstance(x, ast.BuiltinBLS12381Mlresult):
            out.append(DefaultUni.BLS12_381_MlResult)
        else:
            raise TypeError(f"not a uplc constant: {type(x).__name__}")
    return out.pop()
