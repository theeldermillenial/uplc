"""Alpha-equivalence of named terms: ``instance Eq (Term Name uni fun ann)``.

Haskell (plutus-core 1.71.0.0):

* ``eqTermM`` in ``UntypedPlutusCore/Core/Instance/Eq.hs`` walks two terms in
  lockstep. Constructors must match, constants and builtins are compared by
  value, the fields of ``constr`` and the branches of ``case`` must have the
  same length (``zipExact``).
* ``withTwinBindings`` in ``PlutusCore/Eq.hs`` records, at every ``lam``, that
  the two binders name each other. ``eqNameM`` then accepts two variables if
  both are bound and map to each other, or if both are free and have the same
  unique.

``PlutusConformance.Common.compareAlphaEq`` compares an evaluated program with
the expected one by this ``==``. The conformance tier and the optimizer property
tests compare with :func:`eq_program` and :func:`eq_term`. It is test support:
the node never compares terms.

The walk keeps the binders of each side as a map from name to binding depth (a
de Bruijn level). Two bound variables map to each other exactly when they have
the same level, which is the bilateral renaming of ``withTwinBindings``. The
walk is iterative, so terms of any depth compare.

A name here has no unique: this library keeps a variable's name as its text,
so binders and variables are matched by text and two free variables are equal
when their texts are. Haskell's parser derives the unique from the text
(``x-3`` has the unique 3, a bare ``x`` a fresh one per distinct text), so the
two can disagree only on names written with a ``-N`` suffix.

Two representation details of this library are normalised first:

* a closure that still carries a captured state is discharged (as
  :func:`uplc.ast._dumps_term` does), and
* a ``ForcedBuiltIn`` (a builtin with forces and arguments, as discharge
  returns it) is compared as the term it stands for,
  ``[(force ... (builtin f)) a1 ... an]``. Every builtin takes its forces
  before its arguments.

Constants compare by their textual form, ``(con <type> <value>)``. It names
the type and is injective on values, so it agrees with Haskell's
``eqM con1 con2`` (type tag, then value). The Python ``==`` of the builtin
constant classes cannot be used: ``BuiltinInteger.__eq__`` returns a
``BuiltinBool``, which is always truthy.
"""

from __future__ import annotations

from .ast import (
    AST,
    Apply,
    BoundStateDelay,
    BoundStateLambda,
    BuiltIn,
    Case,
    Constant,
    Constr,
    Error,
    Force,
    ForcedBuiltIn,
    Program,
    Variable,
)

# Markers on the work stack: leave a binder after its body has been compared.
_UNBIND = object()


def _normalise(t: AST) -> AST:
    if isinstance(t, (BoundStateLambda, BoundStateDelay)) and t.state:
        t = t.discharge()
    if isinstance(t, ForcedBuiltIn) and (t.applied_forces or t.bound_arguments):
        out: AST = BuiltIn(t.builtin)
        for _ in range(t.applied_forces):
            out = Force(out)
        for a in t.bound_arguments:
            out = Apply(out, a)
        return out
    return t


def eq_term(t1: AST, t2: AST) -> bool:
    """``t1 == t2`` up to the names of bound variables (``eqTermM``)."""
    env1: dict = {}
    env2: dict = {}
    depth = 0
    stack: list = [(t1, t2)]
    while stack:
        task = stack.pop()
        if task[0] is _UNBIND:
            _, n1, old1, n2, old2 = task
            depth -= 1
            if old1 is None:
                del env1[n1]
            else:
                env1[n1] = old1
            if old2 is None:
                del env2[n2]
            else:
                env2[n2] = old2
            continue
        a, b = _normalise(task[0]), _normalise(task[1])
        if isinstance(a, Constant):
            if not isinstance(b, Constant) or a.dumps() != b.dumps():
                return False
        elif isinstance(a, Variable):
            if not isinstance(b, Variable):
                return False
            l1, l2 = env1.get(a.name), env2.get(b.name)
            if l1 is None and l2 is None:
                if a.name != b.name:
                    return False
            elif l1 != l2:
                return False
        elif isinstance(a, BoundStateLambda):
            if not isinstance(b, BoundStateLambda):
                return False
            n1, n2 = a.var_name, b.var_name
            stack.append((_UNBIND, n1, env1.get(n1), n2, env2.get(n2)))
            env1[n1] = depth
            env2[n2] = depth
            depth += 1
            stack.append((a.term, b.term))
        elif isinstance(a, BoundStateDelay):
            if not isinstance(b, BoundStateDelay):
                return False
            stack.append((a.term, b.term))
        elif isinstance(a, ForcedBuiltIn):
            # A bare builtin (no forces, no arguments) after _normalise.
            if not isinstance(b, ForcedBuiltIn) or a.builtin != b.builtin:
                return False
        elif isinstance(a, Apply):
            if not isinstance(b, Apply):
                return False
            stack.append((a.x, b.x))
            stack.append((a.f, b.f))
        elif isinstance(a, Force):
            if not isinstance(b, Force):
                return False
            stack.append((a.term, b.term))
        elif isinstance(a, Error):
            if not isinstance(b, Error):
                return False
        elif isinstance(a, Constr):
            if (
                not isinstance(b, Constr)
                or a.tag != b.tag
                or len(a.fields) != len(b.fields)
            ):
                return False
            stack.extend(zip(reversed(a.fields), reversed(b.fields)))
        elif isinstance(a, Case):
            if not isinstance(b, Case) or len(a.branches) != len(b.branches):
                return False
            stack.extend(zip(reversed(a.branches), reversed(b.branches)))
            stack.append((a.scrutinee, b.scrutinee))
        else:
            raise TypeError(f"not a term: {type(a).__name__}")
    return True


def eq_program(p1: Program, p2: Program) -> bool:
    """``Eq (Program name uni fun ann)``: the same version and alpha-equal terms."""
    return tuple(p1.version) == tuple(p2.version) and eq_term(p1.term, p2.term)
