"""Builtin applications that fail while their arguments are unlifted.

Haskell unlifts a saturated builtin's arguments left to right and stops at the
first failure (``toMonoF``, a ``ReadKnownM`` chain, PlutusCore/Builtin/Meaning.hs:231-260):
an argument of the wrong type is a structural ``UnliftingMachineError``, one
out of the bounds of its Haskell type (``Int``, ``Word8``, ``Word64``) an
operational ``CekEvaluationFailure``, and either happens before the builtin's
cost is spent. A ``SomeConstant`` argument (the polymorphic list, pair and
array builtins) only has to be a constant; its shape is checked by the
denotation, after costing (PlutusCore/Default/Builtins.hs). List arguments of
a concrete element type (``[Data]``, ``[Integer]``, ``[ByteString]``,
``[Element]``) unlift with their element type, before costing.

``tests/oracle/record_unlifting_order.py`` records the Haskell ``uplc``'s
error class and budget for each into ``tests/golden/unlifting_order.golden.json``.
"""

#: name -> the program's body (``(program 1.1.0 <body>)``).
CASES = {
    # Left to right: an operational bound on an earlier argument wins over a
    # type mismatch on a later one, and the other way round.
    "slice_int_bound_before_type": "[(builtin sliceByteString) (con integer 99999999999999999999) (con integer 0) (con integer 5)]",
    "slice_type_before_int_bound": "[(builtin sliceByteString) (con bytestring #00) (con integer 99999999999999999999) (con bytestring #00)]",
    "constr_data_word64_before_type": "[(builtin constrData) (con integer -1) (con integer 0)]",
    "constr_data_type_before_word64": "[(builtin constrData) (con bytestring #) (con integer -1)]",
    "constr_data_word64_then_list_elem": "[(builtin constrData) (con integer -1) (con (list integer) [])]",
    "constr_data_list_elem_type": "[(builtin constrData) (con integer 0) (con (list integer) [1])]",
    "constr_data_non_constant": "[(builtin constrData) (con integer 0) (lam x x)]",
    "replicate_byte_type_before_word8": "[(builtin replicateByte) (con bytestring #) (con integer 256)]",
    "index_array_int_bound": "[(force (builtin indexArray)) (con (array integer) [1]) (con integer 99999999999999999999)]",
    "index_array_not_array": "[(force (builtin indexArray)) (con integer 0) (con integer 0)]",
    "index_array_not_array_int_bound": "[(force (builtin indexArray)) (con integer 0) (con integer 99999999999999999999)]",
    "shift_int_bound": "[(builtin shiftByteString) (con bytestring #00) (con integer 99999999999999999999)]",
    # List arguments of a concrete element type: before costing.
    "list_data_elem_type": "[(builtin listData) (con (list integer) [1])]",
    "list_data_not_list": "[(builtin listData) (con integer 1)]",
    "map_data_elem_type": "[(builtin mapData) (con (list integer) [])]",
    "map_data_pair_elem_type": "[(builtin mapData) (con (list (pair integer data)) [])]",
    "write_bits_elem_type": "[(builtin writeBits) (con bytestring #00) (con (list bytestring) []) (con bool True)]",
    "g1_msm_scalars_elem_type": "[(builtin bls12_381_G1_multiScalarMul) (con (list bytestring) [#00]) (con (list bytestring) [])]",
    "g1_msm_points_elem_type": "[(builtin bls12_381_G1_multiScalarMul) (con (list integer) [1]) (con (list bytestring) [#00])]",
    "g2_msm_points_elem_type": "[(builtin bls12_381_G2_multiScalarMul) (con (list integer) []) (con (list integer) [])]",
    "keep_policies_elem_type": "[(builtin keepPolicies) (con (list integer) [1]) (con integer 0)]",
    "keep_policies_value_type": "[(builtin keepPolicies) (con (list bytestring) []) (con integer 0)]",
    "drop_policies_elem_type": "[(builtin dropPolicies) (con (list integer) []) (con integer 0)]",
    "multi_index_indices_elem_type": "[(force (builtin multiIndexArray)) (con (array integer) [1]) (con (list bytestring) [])]",
    "multi_index_not_array": "[(force (builtin multiIndexArray)) (con integer 0) (con (list integer) [])]",
    # ``SomeConstant`` arguments: any constant unlifts; the shape check is
    # the denotation's, after costing.
    "head_list_not_list": "[(force (builtin headList)) (con integer 1)]",
    "head_list_non_constant": "[(force (builtin headList)) (lam x x)]",
    "tail_list_not_list": "[(force (builtin tailList)) (con integer 1)]",
    "null_list_not_list": "[(force (builtin nullList)) (con (pair integer integer) (1, 2))]",
    "choose_list_not_list": "[(force (force (builtin chooseList))) (con integer 1) (con unit ()) (con unit ())]",
    "fst_pair_not_pair": "[(force (force (builtin fstPair))) (con (list integer) [])]",
    "snd_pair_not_pair": "[(force (force (builtin sndPair))) (con integer 0)]",
    "mk_cons_not_list": "[(force (builtin mkCons)) (con integer 1) (con integer 2)]",
    "mk_cons_elem_mismatch": "[(force (builtin mkCons)) (con bytestring #) (con (list integer) [])]",
    "drop_list_not_list": "[(force (builtin dropList)) (con integer 1) (con integer 2)]",
    "drop_list_count_type": "[(force (builtin dropList)) (con bytestring #) (con (list integer) [])]",
    "length_of_array_not_array": "[(force (builtin lengthOfArray)) (con (list integer) [])]",
    "list_to_array_not_list": "[(force (builtin listToArray)) (con integer 1)]",
    # Bounds a denotation checks (``BuiltinResult``): after costing.
    "g1_scalar_mul_bound": "[(builtin bls12_381_G1_scalarMul) (con integer 1044388881413152506691752710716624382579964249047383780384233483283953907971557456848826811934997558340890106714439262837987573438185793607263236087851365277945956976543709998340361590134383718314428070011855946226376318839397712745672334684344586617496807908705803704071284048740118609114467977783598029006686938976881787785946905630190260940599579453432823469303026696443059025015972399867714215541693835559885291486318237914434496734087811872639496475100189041349008417061675093668333850551032972088269550769983616369411933015213796825837188091833656751221318492846368125550225998300412344784862595674492194617023806505913245610825731835380087608622102834270197698202313169017678006675195485079921636419370285375124784014907159135459982790513399611551794271106831134090584272884279791554849782954323534517065223269061394905987693002122963395687782878948440616007412945674919823050571642377154816321380631045902916136926708342856440730447899971901781465763473223850267253059899795996090799469201774624817718449867455659250178329070473119433165550807568221846571746373296884912819520317457002440926616910874148385078411929804522981857338977648103126085903001302413467189726673216491511131602920781738033436090243804708340403154190336) (con bls12_381_G1_element 0xc00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000)]",
    "write_bits_input_too_long": "[(builtin writeBits) (con bytestring #"
    + "00" * 4097
    + ") (con (list integer) []) (con bool True)]",
    # Concrete arguments other than lists, as a control.
    "if_then_else_not_bool": "[(force (builtin ifThenElse)) (con integer 1) (con unit ()) (con unit ())]",
    "choose_data_not_data": "[(force (builtin chooseData)) (con integer 1) (con unit ()) (con unit ()) (con unit ()) (con unit ()) (con unit ())]",
    "un_i_data_wrong_constructor": "[(builtin unIData) (con data (B #))]",
}

#: Failures whose error message shows a 5001-digit integer, past Python's
#: default ``sys.set_int_max_str_digits`` (4300): they must fail the same way
#: if a host process lowers that limit again.
HUGE = "1" + "0" * 5000
HUGE_INT_CASES = {
    "huge_int_case": f"(case (con integer {HUGE}) (con unit ()))",
    "huge_int_slice": f"[(builtin sliceByteString) (con integer {HUGE}) (con integer 0) (con bytestring #00)]",
    "huge_int_head_list": f"[(force (builtin headList)) (con integer {HUGE})]",
    "huge_int_write_bits": f"[(builtin writeBits) (con bytestring #00) (con (list integer) [{HUGE}]) (con bool True)]",
}
CASES.update(HUGE_INT_CASES)

#: Restricting mode (``uplc evaluate -R cpu:mem``): a budget below the builtin's
#: cost. An error raised while unlifting comes first; one raised by the
#: denotation is preceded by running out of budget (``CekOutOfExError``).
RESTRICTING = {
    case: (1000, 1000)
    for case in (
        "g1_msm_scalars_elem_type",
        "keep_policies_elem_type",
        "constr_data_list_elem_type",
        "slice_int_bound_before_type",
        "head_list_not_list",
        "fst_pair_not_pair",
        "index_array_not_array",
        "g1_scalar_mul_bound",
        "write_bits_input_too_long",
    )
}
