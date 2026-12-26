"""A seeded corpus of random closed UPLC terms, for the differential against Haskell.

``tests/golden/random_terms.golden.json`` holds what the plutus 1.71.0.0
release ``uplc evaluate`` gives for every term here, under builtin semantics
variant G with its default cost model (model E:
``cekCostModelForVariant DefaultFunSemanticsVariantG = cekCostModelVariantE``,
plutus-core/plutus-core/src/PlutusCore/Evaluation/Machine/ExBudgetingDefaults.hs:159,
and ``defaultCekParametersG``, ibid. :232-236, which ``uplc evaluate`` loads
through ``defaultCekParametersForVariant``,
plutus-executables/executables/uplc/Main.hs:821, with
``standaloneCaserBuiltin = defaultCaserBuiltinFor newestPV``,
plutus-ledger-api/executables/src/PlutusCore/Executable/Eval.hs:39-40). That is
what plutus-conformance's ``haskell/Spec.hs`` runs (``mkCekEvaluator
runCekNoEmit``: counting mode, variant G, cost model E).

The terms are drawn by Hypothesis from this fork's own strategies
(``tests/test_roundtrips.py``: ``uplc_expr``, ``uplc_constant``, ``uplc_data``
and the closed ``uplc_expr_valid``) with a fixed seed per group, plus
type-directed builtin applications built on those same strategies so that
every builtin is applied to arguments of its Haskell type
(``toBuiltinMeaning``, plutus-core/plutus-core/src/PlutusCore/Default/Builtins.hs),
and sometimes to arguments of the wrong type, with the wrong number of forces
or partially. The groups:

* ``generic``: ``uplc_program_valid`` (closed, version-correct programs);
* ``applied``: a closed term applied to random arguments and forced, so its
  body runs;
* ``builtin-<name>``: one group per ``BuiltInFun`` (all 106, batch 7 included:
  ``uplc evaluate`` accepts it under variant G);
* ``case``: ``case`` over ``constr`` values and over constants of every
  builtin type the caser knows (``defaultCaserBuiltinFor newestPV``), with too
  few, too many and mismatched branches;
* ``delay-force-error``: ``delay``/``force`` on every kind of value, and
  ``error`` in function, argument, field and scrutinee position;
* ``sizes``: the integer and bytestring builtins whose costs depend on their
  argument sizes, on arguments whose sizes differ by many words or bytes (the
  small draws above leave ``subtracted_sizes`` memory models at their minimum).

The programs are generated once and stored in the golden file (as flat, the
bytes a script carries on chain, or as text for the few holding BLS12-381
points, which have no flat encoding): Hypothesis' draws depend on its version,
so the test reads the stored programs and never regenerates them.
"""

from __future__ import annotations

import sys
from pathlib import Path

import hypothesis
from frozenlist2 import frozenlist
from hypothesis import HealthCheck, Phase
from hypothesis import strategies as hst

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.test_roundtrips import (  # noqa: E402
    uplc_builtin_boolean,
    uplc_builtin_bytestring,
    uplc_builtin_integer,
    uplc_builtin_string,
    uplc_builtin_unit,
    uplc_constant,
    uplc_data,
    uplc_expr_valid,
    uplc_program_valid,
)
from uplc.ast import (  # noqa: E402
    AST,
    Apply,
    BuiltIn,
    BuiltInFun,
    BuiltinArray,
    BuiltinByteString,
    BuiltinInteger,
    BuiltinList,
    BuiltinPair,
    BuiltinValue,
    Case,
    Constr,
    Delay,
    Error,
    Force,
    Lambda,
    PlutusByteString,
    PlutusConstr,
    PlutusInteger,
    PlutusList,
    PlutusMap,
    Program,
    Variable,
)
from uplc.ast import (  # noqa: E402
    BuiltinBLS12381G1Element,
    BuiltinBLS12381G2Element,
)
from uplc.util import UnboundVariableVisitor  # noqa: E402
from pyblst import BlstP1Element, BlstP2Element  # noqa: E402

SEED = 20261225
V110 = (1, 1, 0)

# --- argument strategies by Haskell type ------------------------------------------------

small_int = hst.builds(BuiltinInteger, hst.integers(min_value=-3, max_value=70))
integer = hst.one_of(uplc_builtin_integer, small_int)
int128 = hst.integers(min_value=-(2**127), max_value=2**127 - 1)
bytestring = hst.one_of(
    uplc_builtin_bytestring,
    hst.builds(BuiltinByteString, hst.binary(min_size=1, max_size=8)),
)
string = uplc_builtin_string
boolean = uplc_builtin_boolean
unit = uplc_builtin_unit
data = uplc_data
closed_expr = uplc_expr_valid
anything = hst.one_of(uplc_constant, closed_expr)


def sized_bytes(*sizes: int):
    return hst.one_of(
        *(
            hst.builds(BuiltinByteString, hst.binary(min_size=n, max_size=n))
            for n in sizes
        ),
        bytestring,
    )


def list_of(elem, sample):
    """A homogeneous list constant (``DefaultUniList``), as the fork's own strategy builds them."""
    return hst.builds(
        lambda xs, s: BuiltinList(frozenlist(xs), s),
        hst.lists(elem, max_size=5),
        sample,
    )


def array_of(elem, sample):
    return hst.builds(
        lambda xs, s: BuiltinArray(frozenlist(xs), s),
        hst.lists(elem, max_size=5),
        sample,
    )


# One element strategy per list element type; ``sample`` gives the type of an empty list.
LIST_ELEMS = {
    "integer": (integer, hst.just(BuiltinInteger(0))),
    "bytestring": (bytestring, hst.just(BuiltinByteString(b""))),
    "string": (string, uplc_builtin_string),
    "bool": (boolean, uplc_builtin_boolean),
    "unit": (unit, unit),
    "data": (data, hst.just(PlutusInteger(0))),
    "pair-data": (
        hst.builds(BuiltinPair, data, data),
        hst.just(BuiltinPair(PlutusInteger(0), PlutusInteger(0))),
    ),
}
any_list = hst.one_of(*(list_of(e, s) for e, s in LIST_ELEMS.values()))
int_list = list_of(*LIST_ELEMS["integer"])
small_int_list = list_of(small_int, hst.just(BuiltinInteger(0)))
data_list = list_of(*LIST_ELEMS["data"])
pair_data_list = list_of(*LIST_ELEMS["pair-data"])
bytestring_list = list_of(*LIST_ELEMS["bytestring"])
any_array = hst.one_of(*(array_of(e, s) for e, s in LIST_ELEMS.values()))
pair = hst.builds(BuiltinPair, uplc_constant, uplc_constant)


def builtin_app(fun: BuiltInFun, args, forces: int) -> AST:
    t: AST = BuiltIn(fun)
    for _ in range(forces):
        t = Force(t)
    for a in args:
        t = Apply(t, a)
    return t


# BLS12-381 points have no flat encoding, so they enter as terms that build them.
def hash_to(fun: BuiltInFun):
    return hst.builds(
        lambda m, d: builtin_app(fun, [m, d], 0),
        bytestring,
        hst.builds(BuiltinByteString, hst.binary(max_size=4)),
    )


g1 = hash_to(BuiltInFun.Bls12_381_G1_HashToGroup)
g2 = hash_to(BuiltInFun.Bls12_381_G2_HashToGroup)
ml = hst.builds(
    lambda a, b: builtin_app(BuiltInFun.Bls12_381_MillerLoop, [a, b], 0), g1, g2
)


def mk_list_term(elem, empty: AST):
    """``mkCons`` chains: the only way to build a list of BLS points in flat."""

    def build(xs):
        t = empty
        for x in xs:
            t = builtin_app(BuiltInFun.MkCons, [x, t], 1)
        return t

    return hst.builds(build, hst.lists(elem, max_size=3))


def _point_sample(cls, elem_cls, hex_point: str):
    return cls(elem_cls.uncompress(bytes.fromhex(hex_point)))


# The generators (compressed), as in tests/oracle/semantics_variant_cases.py.
G1_GEN = "97f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb"
G2_GEN = (
    "93e02b6052719f607dacd3a088274f65596bd0d09920b61ab5da61bbdc7f5049334cf11213945d57"
    "e5ac7d055d042b7e024aa2b2f08f0a91260805272dc51051c6e47ad4fa403b02b4510b647ae3d177"
    "0bac0326a805bbefd48056c8c121bdb8"
)
# An empty list of points: its element type needs a sample point. The flat
# encoder writes only the type tag of an empty list, so it stays encodable.
EMPTY_G1_LIST = BuiltinList(
    [], _point_sample(BuiltinBLS12381G1Element, BlstP1Element, G1_GEN)
)
EMPTY_G2_LIST = BuiltinList(
    [], _point_sample(BuiltinBLS12381G2Element, BlstP2Element, G2_GEN)
)
g1_list = mk_list_term(g1, EMPTY_G1_LIST)
g2_list = mk_list_term(g2, EMPTY_G2_LIST)


def value_entries():
    keys = hst.one_of(
        hst.sampled_from([b"", b"\x01", b"\xaa"]), hst.binary(max_size=33)
    )
    qty = hst.one_of(hst.integers(min_value=-5, max_value=5), int128)
    return hst.dictionaries(keys, hst.dictionaries(keys, qty, max_size=3), max_size=3)


def _value_from(entries: dict) -> AST:
    outer = []
    for c in sorted(entries):
        inner = tuple(
            (t, q) for t, q in sorted(entries[c].items()) if q != 0 and len(t) <= 32
        )
        if inner and len(c) <= 32:
            outer.append((c, inner))
    return BuiltinValue(tuple(outer))


def _value_data(entries: dict) -> AST:
    """The ``Data`` form of a value (unchecked: keys may be long, quantities zero)."""
    return PlutusMap(
        {
            PlutusByteString(c): PlutusMap(
                {PlutusByteString(t): PlutusInteger(q) for t, q in inner.items()}
            )
            for c, inner in entries.items()
        }
    )


value = hst.one_of(
    hst.builds(_value_from, value_entries()),
    hst.builds(
        lambda e: builtin_app(BuiltInFun.UnValueData, [_value_data(e)], 0),
        value_entries(),
    ),
)
value_data = hst.one_of(hst.builds(_value_data, value_entries()), data)
currency_key = hst.one_of(
    hst.builds(BuiltinByteString, hst.sampled_from([b"", b"\x01", b"\xaa"])),
    hst.builds(BuiltinByteString, hst.binary(max_size=33)),
)
quantity = hst.one_of(
    small_int, hst.builds(BuiltinInteger, int128), uplc_builtin_integer
)


@hst.composite
def mk_cons_args(draw):
    family = draw(hst.sampled_from(sorted(LIST_ELEMS)))
    elem, sample = LIST_ELEMS[family]
    return [draw(elem), draw(list_of(elem, sample))]


# --- builtin signatures (Haskell ``toBuiltinMeaning``, Builtins.hs) ---------------------

F = BuiltInFun
SIGNATURES: dict = {}


def sig(funs, forces, *args):
    for f in funs if isinstance(funs, (list, tuple)) else [funs]:
        SIGNATURES[f] = (forces, args)


sig(
    [
        F.AddInteger,
        F.SubtractInteger,
        F.MultiplyInteger,
        F.DivideInteger,
        F.QuotientInteger,
        F.RemainderInteger,
        F.ModInteger,
        F.EqualsInteger,
        F.LessThanInteger,
        F.LessThanEqualsInteger,
    ],
    0,
    integer,
    integer,
)
sig(
    [
        F.AppendByteString,
        F.EqualsByteString,
        F.LessThanByteString,
        F.LessThanEqualsByteString,
    ],
    0,
    bytestring,
    bytestring,
)
sig(F.ConsByteString, 0, integer, bytestring)
sig(F.SliceByteString, 0, small_int, small_int, bytestring)
sig(F.LengthOfByteString, 0, bytestring)
sig(F.IndexByteString, 0, bytestring, small_int)
sig(
    [
        F.Sha2_256,
        F.Sha3_256,
        F.Blake2b_256,
        F.Keccak_256,
        F.Blake2b_224,
        F.Ripemd_160,
        F.ComplementByteString,
        F.CountSetBits,
        F.FindFirstSetBit,
        F.DecodeUtf8,
    ],
    0,
    bytestring,
)
sig(F.VerifyEd25519Signature, 0, sized_bytes(32), bytestring, sized_bytes(64))


@hst.composite
def ed25519_args(draw):
    """A real signature (PyNaCl), sometimes with one byte of key, message or signature changed."""
    from nacl.signing import SigningKey

    key = SigningKey(draw(hst.binary(min_size=32, max_size=32)))
    msg = draw(hst.binary(max_size=40))
    args = [bytes(key.verify_key), msg, key.sign(msg).signature]
    i = draw(hst.integers(min_value=-1, max_value=2))
    if i >= 0 and args[i]:
        j = draw(hst.integers(min_value=0, max_value=len(args[i]) - 1))
        b = bytearray(args[i])
        b[j] ^= 1 << draw(hst.integers(min_value=0, max_value=7))
        args[i] = bytes(b)
    return [BuiltinByteString(a) for a in args]


#: The order of the secp256k1 group.
SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def _flip_one(draw, args: list) -> list:
    """Sometimes flip one bit of the key, the message or the signature."""
    i = draw(hst.integers(min_value=-1, max_value=len(args) - 1))
    if i >= 0 and args[i]:
        j = draw(hst.integers(min_value=0, max_value=len(args[i]) - 1))
        b = bytearray(args[i])
        b[j] ^= 1 << draw(hst.integers(min_value=0, max_value=7))
        args[i] = bytes(b)
    return [BuiltinByteString(a) for a in args]


@hst.composite
def schnorr_args(draw):
    """A real BIP-340 signature (libsecp256k1), sometimes with one bit changed."""
    from pysecp256k1 import extrakeys, schnorrsig

    sk = draw(hst.integers(min_value=1, max_value=SECP256K1_N - 1)).to_bytes(32, "big")
    kp = extrakeys.keypair_create(sk)
    xonly, _ = extrakeys.keypair_xonly_pub(kp)
    msg = draw(hst.binary(max_size=40))
    sig = schnorrsig.schnorrsig_sign_custom(kp, msg, bytes(32))
    return _flip_one(draw, [extrakeys.xonly_pubkey_serialize(xonly), msg, sig])


@hst.composite
def ecdsa_args(draw):
    """A real ECDSA signature over a 32-byte hash (libsecp256k1, low-s), sometimes with one bit changed."""
    import pysecp256k1

    sk = draw(hst.integers(min_value=1, max_value=SECP256K1_N - 1)).to_bytes(32, "big")
    pk = pysecp256k1.ec_pubkey_serialize(pysecp256k1.ec_pubkey_create(sk))
    msg = draw(hst.binary(min_size=32, max_size=32))
    sig = pysecp256k1.ecdsa_signature_serialize_compact(pysecp256k1.ecdsa_sign(sk, msg))
    return _flip_one(draw, [pk, msg, sig])


sig(
    F.VerifyEcdsaSecp256k1Signature,
    0,
    sized_bytes(33),
    sized_bytes(32),
    sized_bytes(64),
)
sig(F.VerifySchnorrSecp256k1Signature, 0, sized_bytes(32), bytestring, sized_bytes(64))
sig([F.AppendString, F.EqualsString], 0, string, string)
sig(F.EncodeUtf8, 0, string)
sig(F.IfThenElse, 1, boolean, anything, anything)
sig(F.ChooseUnit, 1, unit, anything)
sig(F.Trace, 1, string, anything)
sig([F.FstPair, F.SndPair], 2, pair)
sig(F.ChooseList, 2, any_list, anything, anything)
sig([F.HeadList, F.TailList, F.NullList], 1, any_list)
sig(F.ChooseData, 1, data, anything, anything, anything, anything, anything)
sig(F.ConstrData, 0, integer, data_list)
sig(F.MapData, 0, pair_data_list)
sig(F.ListData, 0, data_list)
sig(F.IData, 0, integer)
sig(F.BData, 0, bytestring)
sig(F.SerialiseData, 0, data)
# Each destructor gets mostly its own constructor of Data, sometimes any Data.
sig(
    F.UnConstrData,
    0,
    hst.one_of(
        data,
        hst.builds(
            lambda t, xs: PlutusConstr(t, frozenlist(xs)),
            hst.integers(0, 2**64 - 1),
            hst.lists(data, max_size=3),
        ),
    ),
)
sig(
    F.UnMapData,
    0,
    hst.one_of(
        data,
        hst.builds(
            lambda kv: PlutusMap(dict(kv)),
            hst.lists(
                hst.tuples(hst.builds(PlutusInteger, hst.integers()), data), max_size=3
            ),
        ),
    ),
)
sig(
    F.UnListData,
    0,
    hst.one_of(
        data,
        hst.builds(lambda xs: PlutusList(frozenlist(xs)), hst.lists(data, max_size=3)),
    ),
)
sig(F.UnIData, 0, hst.one_of(data, hst.builds(PlutusInteger, hst.integers())))
sig(F.UnBData, 0, hst.one_of(data, hst.builds(PlutusByteString, hst.binary())))
sig([F.EqualsData, F.MkPairData], 0, data, data)
sig([F.MkNilData, F.MkNilPairData], 0, unit)
sig([F.Bls12_381_G1_Add, F.Bls12_381_G1_Equal], 0, g1, g1)
sig([F.Bls12_381_G1_Neg, F.Bls12_381_G1_Compress], 0, g1)
sig(F.Bls12_381_G1_ScalarMul, 0, integer, g1)
sig(
    F.Bls12_381_G1_Uncompress,
    0,
    hst.one_of(
        sized_bytes(48),
        hst.builds(lambda p: builtin_app(F.Bls12_381_G1_Compress, [p], 0), g1),
    ),
)
sig(
    [F.Bls12_381_G1_HashToGroup, F.Bls12_381_G2_HashToGroup],
    0,
    bytestring,
    hst.one_of(bytestring, sized_bytes(255, 256)),
)
sig([F.Bls12_381_G2_Add, F.Bls12_381_G2_Equal], 0, g2, g2)
sig([F.Bls12_381_G2_Neg, F.Bls12_381_G2_Compress], 0, g2)
sig(F.Bls12_381_G2_ScalarMul, 0, integer, g2)
sig(
    F.Bls12_381_G2_Uncompress,
    0,
    hst.one_of(
        sized_bytes(96),
        hst.builds(lambda p: builtin_app(F.Bls12_381_G2_Compress, [p], 0), g2),
    ),
)
sig(F.Bls12_381_MillerLoop, 0, g1, g2)
sig([F.Bls12_381_MulMlResult, F.Bls12_381_FinalVerify], 0, ml, ml)
sig(F.IntegerToByteString, 0, boolean, small_int, integer)
sig(F.ByteStringToInteger, 0, boolean, bytestring)
sig(
    [F.AndByteString, F.OrByteString, F.XorByteString],
    0,
    boolean,
    bytestring,
    bytestring,
)
sig(F.ReadBit, 0, bytestring, small_int)
sig(F.WriteBits, 0, bytestring, small_int_list, boolean)
sig(F.ReplicateByte, 0, small_int, hst.one_of(small_int, integer))
sig([F.ShiftByteString, F.RotateByteString], 0, bytestring, integer)
sig(
    F.ExpModInteger,
    0,
    integer,
    hst.one_of(small_int, integer),
    hst.one_of(small_int, integer),
)
sig(F.DropList, 1, integer, any_list)
sig(F.LengthOfArray, 1, any_array)
sig(F.ListToArray, 1, any_list)
sig(F.IndexArray, 1, any_array, small_int)
sig(F.MultiIndexArray, 1, any_array, small_int_list)
sig(F.InsertCoin, 0, currency_key, currency_key, quantity, value)
sig(F.LookupCoin, 0, currency_key, currency_key, value)
sig([F.UnionValue, F.ValueContains], 0, value, value)
sig([F.ValueData, F.Policies, F.AssetCount], 0, value)
sig(F.UnValueData, 0, value_data)
sig(F.ScaleValue, 0, quantity, value)
sig([F.KeepPolicies, F.DropPolicies], 0, bytestring_list, value)
# MkCons and the multi-scalar multiplications take dependent arguments, and the
# signature checks also get real signatures: SPECIAL_ARGS below.


@hst.composite
def msm_args(draw, points):
    return [draw(int_list), draw(points)]


SPECIAL_ARGS = {
    F.MkCons: (1, mk_cons_args()),
    F.VerifySchnorrSecp256k1Signature: (
        0,
        hst.one_of(
            schnorr_args(),
            hst.tuples(*SIGNATURES[F.VerifySchnorrSecp256k1Signature][1]).map(list),
        ),
    ),
    F.VerifyEcdsaSecp256k1Signature: (
        0,
        hst.one_of(
            ecdsa_args(),
            hst.tuples(*SIGNATURES[F.VerifyEcdsaSecp256k1Signature][1]).map(list),
        ),
    ),
    F.VerifyEd25519Signature: (
        0,
        hst.one_of(
            ed25519_args(),
            hst.tuples(*SIGNATURES[F.VerifyEd25519Signature][1]).map(list),
        ),
    ),
    F.Bls12_381_G1_MultiScalarMul: (0, msm_args(g1_list)),
    F.Bls12_381_G2_MultiScalarMul: (0, msm_args(g2_list)),
}
assert set(SIGNATURES) | set(SPECIAL_ARGS) == set(BuiltInFun), sorted(
    f.name for f in set(BuiltInFun) - set(SIGNATURES) - set(SPECIAL_ARGS)
)


@hst.composite
def builtin_term(draw, fun: BuiltInFun):
    """``fun`` applied to arguments of its type, sometimes mistyped, mis-forced or partial."""
    if fun in SPECIAL_ARGS:
        forces, args_st = SPECIAL_ARGS[fun]
        args = draw(args_st)
    else:
        forces, arg_sts = SIGNATURES[fun]
        args = [draw(a) for a in arg_sts]
    shape = draw(
        hst.sampled_from(["typed"] * 8 + ["mistyped", "mistyped", "partial", "forces"])
    )
    if shape == "mistyped":
        i = draw(hst.integers(min_value=0, max_value=len(args) - 1))
        args[i] = draw(uplc_constant)
    elif shape == "partial":
        args = args[: draw(hst.integers(min_value=0, max_value=len(args) - 1))]
    elif shape == "forces":
        forces = max(0, forces + draw(hst.sampled_from([-1, 1])))
    return builtin_app(fun, args, forces)


@hst.composite
def applied_term(draw):
    """A closed term applied to arguments and forced, so its body is evaluated."""
    t = draw(closed_expr)
    for _ in range(draw(hst.integers(min_value=1, max_value=3))):
        if draw(hst.booleans()):
            t = Apply(t, draw(anything))
        else:
            t = Force(t)
    return t


case_scrutinee = hst.one_of(
    hst.builds(
        Constr,
        hst.integers(min_value=0, max_value=4),
        hst.lists(anything, max_size=3),
    ),
    boolean,
    unit,
    small_int,
    any_list,
    pair,
    data,
    closed_expr,
)


@hst.composite
def case_term(draw):
    """``case`` over constr values and over the constants the builtin caser handles.

    ``defaultCaserBuiltinFor newestPV`` (PlutusCore/Default/Builtins.hs, the
    ``CaseBuiltin DefaultUni`` instance): ``bool`` (one or two branches),
    ``unit`` (one), ``integer`` (a non-negative index into the branches),
    ``list`` (one or two), ``pair`` (one); anything else is not scrutinizable.
    """
    scrut = draw(case_scrutinee)
    branches = draw(
        hst.lists(
            hst.one_of(
                closed_expr,
                # A branch that uses its arguments: \\x. \\y. y applied to the fields.
                hst.just(Lambda("x", Lambda("y", Variable("y")))),
                hst.just(Lambda("x", Variable("x"))),
            ),
            max_size=5,
        )
    )
    return Case(scrut, branches)


@hst.composite
def delay_force_error_term(draw):
    e = draw(anything)
    shape = draw(hst.integers(min_value=0, max_value=11))
    if shape == 0:
        return Force(Delay(e))
    if shape == 1:
        return Force(Lambda("x", e))
    if shape == 2:
        return Force(draw(uplc_constant))
    if shape == 3:
        return Delay(Error())
    if shape == 4:
        return Force(Delay(Error()))
    if shape == 5:
        return Apply(Error(), e)
    if shape == 6:
        return Apply(Lambda("x", e), Error())
    if shape == 7:
        return Apply(Delay(e), draw(anything))
    if shape == 8:
        return Apply(draw(uplc_constant), e)
    if shape == 9:
        return Constr(draw(hst.integers(min_value=0, max_value=3)), [e, Error()])
    if shape == 10:
        return Case(Error(), [e])
    return Force(Force(Delay(Delay(e))))


# --- drawing ---------------------------------------------------------------------------


def draw_examples(strategy, n: int, seed: int) -> list:
    """``n`` examples of ``strategy``, deterministic for a given Hypothesis version."""
    out: list = []

    @hypothesis.seed(seed)
    @hypothesis.settings(
        database=None,
        max_examples=n,
        phases=[Phase.generate],
        suppress_health_check=list(HealthCheck),
        deadline=None,
    )
    @hypothesis.given(strategy)
    def collect(x):
        out.append(x)

    collect()
    return out


def is_closed(t: AST) -> bool:
    v = UnboundVariableVisitor()
    v.visit(t)
    return not v.unbound


def _program(t: AST) -> Program:
    return Program(V110, t)


# --- argument sizes the costing functions tell apart -------------------------------------
#
# The type-directed draws above keep integers and bytestrings small, and every
# costing function whose memory model is ``subtracted_sizes`` (divideInteger,
# quotientInteger: ``max minimum (intercept + slope * (x - y))``,
# PlutusCore/Evaluation/Machine/CostingFun/Core.hs) gives its minimum on small
# arguments, so a wrong model there went unseen. These draws make the sizes (in
# 64-bit words for integers, bytes for bytestrings) differ by many words.

big_int = hst.builds(
    lambda sign, k, low: BuiltinInteger(sign * (2**k + low)),
    hst.sampled_from([1, -1]),
    hst.integers(min_value=64, max_value=1300),
    hst.integers(min_value=0, max_value=2**64),
)
nonzero_small = hst.builds(
    BuiltinInteger, hst.integers(min_value=1, max_value=70) | hst.integers(-70, -1)
)
long_bytes = hst.builds(BuiltinByteString, hst.binary(min_size=33, max_size=600))
SIZED: dict = {}
for _f in (
    F.DivideInteger,
    F.QuotientInteger,
    F.RemainderInteger,
    F.ModInteger,
):
    SIZED[_f] = hst.one_of(
        hst.tuples(big_int, nonzero_small),
        hst.tuples(nonzero_small, big_int),
        hst.tuples(big_int, big_int),
    )
for _f in (
    F.AddInteger,
    F.SubtractInteger,
    F.MultiplyInteger,
    F.EqualsInteger,
    F.LessThanInteger,
    F.LessThanEqualsInteger,
):
    SIZED[_f] = hst.one_of(hst.tuples(big_int, small_int), hst.tuples(big_int, big_int))
SIZED[F.ExpModInteger] = hst.tuples(
    big_int,
    hst.builds(BuiltinInteger, hst.integers(min_value=0, max_value=40)),
    hst.builds(BuiltinInteger, hst.integers(min_value=2**64, max_value=2**900)),
)
SIZED[F.ByteStringToInteger] = hst.tuples(boolean, long_bytes)
SIZED[F.IntegerToByteString] = hst.tuples(
    boolean,
    hst.builds(BuiltinInteger, hst.integers(min_value=0, max_value=200)),
    big_int,
)
for _f in (
    F.ComplementByteString,
    F.CountSetBits,
    F.FindFirstSetBit,
    F.LengthOfByteString,
):
    SIZED[_f] = hst.tuples(long_bytes)
for _f in (F.AppendByteString, F.EqualsByteString, F.LessThanByteString):
    SIZED[_f] = hst.tuples(long_bytes, hst.one_of(long_bytes, bytestring))
for _f in (F.AndByteString, F.OrByteString, F.XorByteString):
    SIZED[_f] = hst.tuples(boolean, long_bytes, hst.one_of(long_bytes, bytestring))
for _f in (F.ShiftByteString, F.RotateByteString):
    SIZED[_f] = hst.tuples(
        long_bytes, hst.builds(BuiltinInteger, hst.integers(-5000, 5000))
    )
SIZED[F.ConsByteString] = hst.tuples(small_int, long_bytes)
SIZED[F.SliceByteString] = hst.tuples(small_int, small_int, long_bytes)


@hst.composite
def sized_term(draw):
    """A builtin of :data:`SIZED` applied to arguments whose sizes differ widely."""
    fun = draw(hst.sampled_from(sorted(SIZED, key=lambda f: f.value)))
    return builtin_app(fun, list(draw(SIZED[fun])), 0)


#: Group -> (strategy of programs, number of draws). New groups go at the end, so
#: the seeds (``SEED + index``) and cases of the earlier ones do not move.
def groups() -> dict:
    g = {
        "generic": (uplc_program_valid, 500),
        "applied": (hst.builds(_program, applied_term()), 300),
        "case": (hst.builds(_program, case_term()), 250),
        "delay-force-error": (hst.builds(_program, delay_force_error_term()), 120),
    }
    for fun in BuiltInFun:
        g[f"builtin-{fun.name}"] = (hst.builds(_program, builtin_term(fun)), 16)
    g["sizes"] = (hst.builds(_program, sized_term()), 240)
    return g


def generate() -> dict:
    """Case id -> program, for every group (closed programs only)."""
    cases: dict = {}
    for gi, (name, (strategy, n)) in enumerate(groups().items()):
        seen = set()
        for i, p in enumerate(draw_examples(strategy, n, SEED + gi)):
            if not is_closed(p.term):
                continue
            key = p.dumps()
            if key in seen:
                continue
            seen.add(key)
            cases[f"{name}/{i:04d}"] = p
    return cases
