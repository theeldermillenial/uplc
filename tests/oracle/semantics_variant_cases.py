"""Programs that exercise the builtin semantics variants, recorded against Haskell.

Each case is a UPLC program. ``tests/golden/semantics_variants.golden.json``
holds what the plutus 1.71.0.0 release ``uplc`` executable gives for it under
every semantics variant: ``uplc evaluate -c -S <variant>`` (counting mode, the
variant's own cost model, ``defaultCaserBuiltinFor newestPV``), run in a local
image built from the plutus 1.71.0.0 release. The programs are generated here,
not stored, because some carry bytestrings of 65537 bytes; the golden file
records the SHA-256 of each program so a change to this module is caught.

The cases cover what depends on the variant (``toBuiltinMeaning semvar``,
plutus-core/plutus-core/src/PlutusCore/Default/Builtins.hs:1100-2330,
2804-2818): the ``CInteger`` bound (D, E), the ``CByteString`` bound (D-G),
``consByteString`` modulo 256 (A, B, D, F) or ``Word8`` (C, E, G), string
costing by byte length (D-G), ``Int`` shift amounts, the ``Word64``
``constrData`` tag, the BLS scalar bound, ``writeBits``' 4096-byte input bound,
the cost model of each variant, casing on builtin values, and batch 7.
"""

import sys

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(0)

G1 = "0x97f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb"
G2 = "0x93e02b6052719f607dacd3a088274f65596bd0d09920b61ab5da61bbdc7f5049334cf11213945d57e5ac7d055d042b7e024aa2b2f08f0a91260805272dc51051c6e47ad4fa403b02b4510b647ae3d1770bac0326a805bbefd48056c8c121bdb8"


def term(f, *args, forces=0):
    t = f"(builtin {f})"
    for _ in range(forces):
        t = f"(force {t})"
    for a in args:
        t = f"[{t} {a}]"
    return t


def app(f, *args, forces=0, version="1.1.0"):
    return f"(program {version} {term(f, *args, forces=forces)})"


I = lambda n: f"(con integer {n})"
B = lambda h: f"(con bytestring #{h})"
S = lambda s: f'(con string "{s}")'
D = lambda s: f"(con data ({s}))"


def variant_cases() -> dict:
    """Cases recorded under all seven variants."""
    cases = {}
    BIG = 2**262143
    for n in (0, 255, 256, 300, -1, -256, -257, 2**64, BIG, -BIG - 1):
        cases[
            f"consByteString-{n if abs(n) < 10**6 else ('big' if n > 0 else 'negbig')}"
        ] = app("consByteString", I(n), B("01"))
    for name, (x, y) in {
        "at-max": (BIG - 1, 1),
        "past-max": (BIG, 0),
        "at-min": (-BIG, -1),
        "past-min": (-BIG - 1, 0),
    }.items():
        for f in (
            "addInteger",
            "subtractInteger",
            "lessThanInteger",
            "lessThanEqualsInteger",
            "equalsInteger",
        ):
            cases[f"{f}-{name}"] = app(f, I(x), I(y))
    for f in (
        "multiplyInteger",
        "divideInteger",
        "quotientInteger",
        "remainderInteger",
        "modInteger",
    ):
        cases[f"{f}-past-max"] = app(f, I(BIG), I(3))
        cases[f"{f}-second-past-min"] = app(f, I(3), I(-BIG - 1))
    # cost shapes
    for f in (
        "divideInteger",
        "quotientInteger",
        "remainderInteger",
        "modInteger",
        "multiplyInteger",
    ):
        cases[f"{f}-cost-big-small"] = app(f, I(2**600 + 12345), I(7))
        cases[f"{f}-cost-small-big"] = app(f, I(7), I(2**600 + 12345))
        cases[f"{f}-cost-equal"] = app(f, I(2**300 + 5), I(2**300 + 3))
        cases[f"{f}-cost-neg"] = app(f, I(-(2**130) - 1), I(2**65 + 7))
    cases["addInteger-cost"] = app("addInteger", I(2**200), I(2**100))
    # bytestring bound
    B65536 = "ab" * 65536
    B65537 = "ab" * 65537
    for f, extra in {
        "sha2_256": (),
        "sha3_256": (),
        "blake2b_256": (),
        "blake2b_224": (),
        "keccak_256": (),
        "ripemd_160": (),
        "complementByteString": (),
        "countSetBits": (),
        "findFirstSetBit": (),
        "lengthOfByteString": (),
    }.items():
        cases[f"{f}-at-bound"] = app(f, B(B65536))
        cases[f"{f}-past-bound"] = app(f, B(B65537))
    cases["appendByteString-past-bound-first"] = app(
        "appendByteString", B(B65537), B("")
    )
    cases["appendByteString-past-bound-second"] = app(
        "appendByteString", B("00"), B(B65537)
    )
    cases["appendByteString-result-past-bound"] = app(
        "appendByteString", B(B65536), B("00")
    )
    cases["equalsByteString-past-bound"] = app("equalsByteString", B(B65537), B("00"))
    cases["lessThanByteString-past-bound"] = app(
        "lessThanByteString", B("00"), B(B65537)
    )
    cases["lessThanEqualsByteString-past-bound"] = app(
        "lessThanEqualsByteString", B(B65537), B(B65537)
    )
    cases["consByteString-past-bound"] = app("consByteString", I(1), B(B65537))
    cases["sliceByteString-past-bound"] = app("sliceByteString", I(0), I(2), B(B65537))
    cases["indexByteString-past-bound"] = app("indexByteString", B(B65537), I(0))
    cases["decodeUtf8-past-bound"] = app("decodeUtf8", B("61" * 65537))
    cases["byteStringToInteger-past-bound"] = app(
        "byteStringToInteger", "(con bool True)", B(B65537)
    )
    cases["andByteString-past-bound"] = app(
        "andByteString", "(con bool False)", B(B65537), B("ff")
    )
    cases["xorByteString-past-bound"] = app(
        "xorByteString", "(con bool True)", B("ff"), B(B65537)
    )
    cases["orByteString-past-bound"] = app(
        "orByteString", "(con bool True)", B("ff"), B(B65537)
    )
    cases["readBit-past-bound"] = app("readBit", B(B65537), I(0))
    cases["shiftByteString-past-bound"] = app("shiftByteString", B(B65537), I(1))
    cases["rotateByteString-past-bound"] = app("rotateByteString", B(B65537), I(1))
    cases["verifyEd25519Signature-msg-past-bound"] = app(
        "verifyEd25519Signature", B("00" * 32), B(B65537), B("00" * 64)
    )
    cases["verifySchnorrSecp256k1Signature-msg-past-bound"] = app(
        "verifySchnorrSecp256k1Signature", B("00" * 32), B(B65537), B("00" * 64)
    )
    cases["verifyEcdsaSecp256k1Signature-msg-past-bound"] = app(
        "verifyEcdsaSecp256k1Signature", B("00" * 33), B(B65537), B("00" * 64)
    )
    cases["bls12_381_G1_hashToGroup-past-bound"] = app(
        "bls12_381_G1_hashToGroup", B(B65537), B("00")
    )
    cases["bls12_381_G2_hashToGroup-past-bound"] = app(
        "bls12_381_G2_hashToGroup", B(B65537), B("00")
    )
    cases["bls12_381_G1_hashToGroup-dst-past-bound"] = app(
        "bls12_381_G1_hashToGroup", B("00"), B("aa" * 65537)
    )
    cases["serialiseData-past-bound"] = app("serialiseData", D(f"B #{B65537}"))
    cases["bData-past-bound"] = app("bData", B(B65537))
    # writeBits bound 4096
    cases["writeBits-at-4096"] = app(
        "writeBits", B("00" * 4096), "(con (list integer) [0])", "(con bool True)"
    )
    cases["writeBits-past-4096"] = app(
        "writeBits", B("00" * 4097), "(con (list integer) [0])", "(con bool True)"
    )
    cases["writeBits-past-4096-no-indices"] = app(
        "writeBits", B("00" * 4097), "(con (list integer) [])", "(con bool True)"
    )
    # shift / rotate
    BS = "33c2f0d68584803b9dc05b3b0b9cbd66"
    for n in (
        1,
        -3,
        2**63 - 1,
        -(2**63),
        2**63,
        -(2**63) - 1,
        2**100,
        -(2**100),
        129,
        128,
    ):
        lab = str(n) if abs(n) < 10**6 else ("p" if n > 0 else "m") + hex(abs(n))
        cases[f"shiftByteString-{lab}"] = app("shiftByteString", B(BS), I(n))
        cases[f"rotateByteString-{lab}"] = app("rotateByteString", B(BS), I(n))
    cases["shiftByteString-empty-big"] = app("shiftByteString", B(""), I(2**70))
    cases["rotateByteString-empty-big"] = app("rotateByteString", B(""), I(2**70))
    # constrData
    for n in (0, 2**64 - 1, 2**64, -1, 2**100):
        lab = str(n) if abs(n) < 10**6 else hex(n)
        cases[f"constrData-{lab}"] = app("constrData", I(n), "(con (list data) [I 1])")
    # Int arguments in every variant
    cases["sliceByteString-start-past-int"] = app(
        "sliceByteString", I(2**63), I(1), B("0102")
    )
    cases["sliceByteString-len-past-int"] = app(
        "sliceByteString", I(0), I(2**63), B("0102")
    )
    cases["sliceByteString-neg"] = app("sliceByteString", I(-5), I(-1), B("0102"))
    cases["sliceByteString-len-int-max"] = app(
        "sliceByteString", I(1), I(2**63 - 1), B("010203")
    )
    cases["indexByteString-past-int"] = app("indexByteString", B("0102"), I(2**64))
    cases["indexByteString-neg"] = app("indexByteString", B("0102"), I(-1))
    cases["indexByteString-at-len"] = app("indexByteString", B("0102"), I(2))
    cases["readBit-past-int"] = app("readBit", B("0102"), I(2**63))
    cases["readBit-neg"] = app("readBit", B("0102"), I(-1))
    cases["writeBits-past-int"] = app(
        "writeBits", B("0102"), f"(con (list integer) [{2**63}])", "(con bool True)"
    )
    cases["replicateByte-word8"] = app("replicateByte", I(2), I(256))
    # strings
    for name, s in {
        "ascii": "Ola",
        "multibyte": "z ∈ ℝ ⇒ x² ≥ 0",
        "empty": "",
        "long": "é" * 300,
        "four": "abcd",
        "emoji": "\U0001f600\U0001f600",
    }.items():
        cases[f"appendString-{name}"] = app("appendString", S(s), S(s))
        cases[f"equalsString-{name}"] = app("equalsString", S(s), S(s + "x"))
        cases[f"encodeUtf8-{name}"] = app("encodeUtf8", S(s))
        cases[f"decodeUtf8-{name}"] = app("decodeUtf8", B(s.encode().hex()))
        cases[f"trace-{name}"] = app("trace", S(s), I(1), forces=1)
    # BLS scalar bounds
    for n in (2**4095 - 1, 2**4095, -(2**4095), -(2**4095) - 1, 2**5000, -3):
        lab = (
            str(n) if abs(n) < 10**6 else ("p" if n > 0 else "m") + str(n.bit_length())
        )
        cases[f"bls12_381_G1_scalarMul-{lab}"] = (
            f"(program 1.1.0 [(builtin bls12_381_G1_compress) {term('bls12_381_G1_scalarMul', I(n), f'(con bls12_381_G1_element {G1})')}])"
        )
        cases[f"bls12_381_G2_scalarMul-{lab}"] = (
            f"(program 1.1.0 [(builtin bls12_381_G2_compress) {term('bls12_381_G2_scalarMul', I(n), f'(con bls12_381_G2_element {G2})')}])"
        )
    # ECDSA / Schnorr key sizes
    PK33 = "0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798"
    PK65 = "0479be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798483ada7726a3c4655da4fbfc0e1108a8fd17b448a68554199c47d08ffb10d4b8"
    SIG = "11" * 64
    cases["verifyEcdsa-pk33"] = app(
        "verifyEcdsaSecp256k1Signature", B(PK33), B("00" * 32), B(SIG)
    )
    cases["verifyEcdsa-pk65"] = app(
        "verifyEcdsaSecp256k1Signature", B(PK65), B("00" * 32), B(SIG)
    )
    cases["verifyEcdsa-msg31"] = app(
        "verifyEcdsaSecp256k1Signature", B(PK33), B("00" * 31), B(SIG)
    )
    cases["verifyEcdsa-sig63"] = app(
        "verifyEcdsaSecp256k1Signature", B(PK33), B("00" * 32), B("11" * 63)
    )
    cases["verifyEcdsa-sig-overflow"] = app(
        "verifyEcdsaSecp256k1Signature", B(PK33), B("00" * 32), B("ff" * 64)
    )
    cases["verifySchnorr-pk32"] = app(
        "verifySchnorrSecp256k1Signature", B(PK33[2:]), B("00" * 5), B(SIG)
    )
    cases["verifySchnorr-pk33"] = app(
        "verifySchnorrSecp256k1Signature", B(PK33), B("00" * 5), B(SIG)
    )
    cases["verifySchnorr-sig63"] = app(
        "verifySchnorrSecp256k1Signature", B(PK33[2:]), B("00" * 5), B("11" * 63)
    )
    cases["verifyEd25519-pk31"] = app(
        "verifyEd25519Signature", B("00" * 31), B(""), B("00" * 64)
    )
    cases["verifyEd25519-sig65"] = app(
        "verifyEd25519Signature", B("00" * 32), B(""), B("00" * 65)
    )
    # unit / data argument types
    cases["mkNilData-integer"] = app("mkNilData", I(0))
    cases["mkNilData-unit"] = app("mkNilData", "(con unit ())")
    cases["mkNilPairData-integer"] = app("mkNilPairData", I(0))
    cases["mkPairData-integers"] = app("mkPairData", I(1), I(2))
    cases["mkPairData-data"] = app("mkPairData", D("I 1"), D("B #00"))
    cases["mkCons-list-type-mismatch"] = app(
        "mkCons", "(con (list integer) [1])", "(con (list (list string)) [])", forces=1
    )
    cases["mkCons-pair-type-mismatch"] = app(
        "mkCons",
        "(con (pair integer bool) (1, True))",
        "(con (list (pair integer integer)) [])",
        forces=1,
    )
    # machine step costs and casing
    cases["lam-steps"] = "(program 1.0.0 [(lam x [(lam y y) x]) (con integer 1)])"
    cases["constr-steps"] = (
        "(program 1.1.0 (case (constr 1 (con integer 1) (con integer 2)) (lam a (lam b a)) (lam a (lam b b))))"
    )
    cases["case-integer-v110"] = (
        "(program 1.1.0 (case (con integer 1) (con integer 10) (con integer 11)))"
    )
    cases["case-data-v110"] = (
        "(program 1.1.0 (case (con data (Constr 0 [I 1])) (lam xs xs)))"
    )
    cases["case-data-v120"] = (
        "(program 1.2.0 (case (con data (Constr 1 [I 1])) (lam xs (con integer 0)) (lam xs xs)))"
    )
    cases["case-data-v120-not-constr"] = (
        "(program 1.2.0 (case (con data (I 1)) (lam xs xs)))"
    )
    cases["case-bool-v100"] = "(program 1.0.0 [(lam x x) (con bool True)])"
    cases["version-130"] = "(program 1.3.0 (con integer 1))"
    cases["version-200"] = "(program 2.0.0 (con integer 1))"
    cases["version-130-case"] = (
        "(program 1.3.0 (case (con data (Constr 0 [])) (lam xs (con integer 5))))"
    )

    return cases


def batch7_and_misc_cases() -> dict:
    """Batch 7 builtins and argument-type checks, recorded under variants A and G."""
    V = lambda s: f"(con value {s})"
    A = "(con (array integer) [10, 20, 30, 40])"
    L = lambda xs, t="integer": f"(con (list {t}) [{', '.join(map(str, xs))}])"
    cases = {}
    cases["multiIndexArray-basic"] = app(
        "multiIndexArray", A, L([3, 0, 0, 2]), forces=1
    )
    cases["multiIndexArray-empty-indices"] = app("multiIndexArray", A, L([]), forces=1)
    cases["multiIndexArray-empty-array"] = app(
        "multiIndexArray", "(con (array bool) [])", L([]), forces=1
    )
    cases["multiIndexArray-oob"] = app("multiIndexArray", A, L([1, 4]), forces=1)
    cases["multiIndexArray-neg"] = app("multiIndexArray", A, L([-1]), forces=1)
    cases["multiIndexArray-huge"] = app("multiIndexArray", A, L([2**70]), forces=1)
    cases["multiIndexArray-1024"] = app("multiIndexArray", A, L([1] * 1024), forces=1)
    cases["multiIndexArray-1025"] = app("multiIndexArray", A, L([1] * 1025), forces=1)
    cases["multiIndexArray-list-of-string"] = app(
        "multiIndexArray", A, "(con (list string) [])", forces=1
    )
    cases["multiIndexArray-on-list"] = app("multiIndexArray", L([1]), L([0]), forces=1)
    cases["multiIndexArray-data"] = app(
        "multiIndexArray", "(con (array data) [I 1, B #00])", L([1, 0, 1]), forces=1
    )
    big = (
        "["
        + ", ".join(f"(#{i:02x}, [(#01, {i + 1}), (#02, -{i})])" for i in range(1, 40))
        + "]"
    )
    V1 = "[(#aa, [(#01, 5), (#02, -3)]), (#bb, [(#01, 7)])]"
    for name, v in {"empty": "[]", "one": V1, "big": big}.items():
        cases[f"policies-{name}"] = app("policies", V(v))
        cases[f"assetCount-{name}"] = app("assetCount", V(v))
        for f in ("keepPolicies", "dropPolicies"):
            cases[f"{f}-{name}-none"] = app(f, L([], "bytestring"), V(v))
            cases[f"{f}-{name}-some"] = app(
                f,
                L(["#aa", "#05", "#zz".replace("zz", "07"), "#bb"], "bytestring"),
                V(v),
            )
            cases[f"{f}-{name}-long-id"] = app(
                f, L(["#" + "aa" * 33, "#aa"], "bytestring"), V(v)
            )
            cases[f"{f}-{name}-dups"] = app(
                f, L(["#aa", "#aa", "#01"], "bytestring"), V(v)
            )
            cases[f"{f}-{name}-wrong-list"] = app(f, L([1]), V(v))
    cases["policies-on-data"] = app("policies", "(con data (I 1))")
    # list element types of data builtins
    cases["constrData-int-list"] = app("constrData", "(con integer 1)", L([1]))
    cases["constrData-empty-int-list"] = app("constrData", "(con integer 1)", L([]))
    cases["listData-int-list"] = app("listData", L([1]))
    cases["listData-empty-int-list"] = app("listData", L([]))
    cases["listData-empty-data-list"] = app("listData", "(con (list data) [])")
    cases["mapData-int-pairs"] = app(
        "mapData", "(con (list (pair integer integer)) [(1, 2)])"
    )
    cases["mapData-empty-int-pairs"] = app(
        "mapData", "(con (list (pair integer integer)) [])"
    )
    cases["mapData-ok"] = app("mapData", "(con (list (pair data data)) [(I 1, B #00)])")
    cases["writeBits-string-list"] = app(
        "writeBits", "(con bytestring #00)", L([], "string"), "(con bool True)"
    )
    cases["writeBits-empty-int-list"] = app(
        "writeBits", "(con bytestring #00)", L([]), "(con bool True)"
    )
    cases["mkCons-data"] = app(
        "mkCons", "(con data (I 1))", "(con (list data) [B #00])", forces=1
    )
    cases["mkCons-data-empty"] = app(
        "mkCons", "(con data (I 1))", "(con (list data) [])", forces=1
    )
    cases["mkCons-nested-empty"] = app(
        "mkCons", "(con (list integer) [])", "(con (list (list integer)) [])", forces=1
    )
    cases["mkCons-integer-onto-data"] = app(
        "mkCons", "(con integer 1)", "(con (list data) [])", forces=1
    )
    cases["bls12_381_G1_hashToGroup-dst-255"] = (
        f"(program 1.1.0 [(builtin bls12_381_G1_compress) [[(builtin bls12_381_G1_hashToGroup) (con bytestring #01)] (con bytestring #{'aa' * 255})]])"
    )
    cases["bls12_381_G1_hashToGroup-dst-256"] = app(
        "bls12_381_G1_hashToGroup",
        "(con bytestring #01)",
        f"(con bytestring #{'aa' * 256})",
    )
    cases["bls12_381_G2_hashToGroup-dst-256"] = app(
        "bls12_381_G2_hashToGroup",
        "(con bytestring #01)",
        f"(con bytestring #{'aa' * 256})",
    )
    cases["unConstrData-big-tag"] = app(
        "unConstrData", f"(con data (Constr {2**70} []))"
    )
    cases["chooseList-wrong"] = app(
        "chooseList", "(con integer 1)", "(con integer 1)", "(con integer 2)", forces=2
    )
    cases["integerToByteString-width-big"] = app(
        "integerToByteString",
        "(con bool True)",
        "(con integer 8193)",
        "(con integer 1)",
    )
    cases["integerToByteString-fits"] = app(
        "integerToByteString",
        "(con bool False)",
        "(con integer 2)",
        "(con integer 65535)",
    )
    cases["integerToByteString-too-small"] = app(
        "integerToByteString",
        "(con bool False)",
        "(con integer 1)",
        "(con integer 65535)",
    )
    cases["integerToByteString-neg"] = app(
        "integerToByteString", "(con bool False)", "(con integer 0)", "(con integer -1)"
    )
    cases["integerToByteString-width-neg"] = app(
        "integerToByteString", "(con bool False)", "(con integer -1)", "(con integer 1)"
    )
    cases["replicateByte-neg"] = app(
        "replicateByte", "(con integer -1)", "(con integer 1)"
    )
    cases["replicateByte-8193"] = app(
        "replicateByte", "(con integer 8193)", "(con integer 1)"
    )
    return cases
