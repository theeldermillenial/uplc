"""Textual-syntax inputs that plutus-core 1.71's parser accepts or rejects.

uplc reads and prints one textual syntax, plutus-core's: types as in
``defaultUni`` / ``defaultUniApplication`` (PlutusCore/Parser/Type.hs), so
``(list a)``, ``(array a)`` and ``(pair a b)``; constants as in ``constant``
(PlutusCore/Parser/Builtin.hs): ``conList`` is ``inBrackets (... `sepBy`
symbol ",")`` (commas between elements, none trailing), ``conPair`` is
``inParens (a , b)``, and ``conData`` only knows ``Constr``/``Map``/``List``/
``I``/``B``. The ``REJECTED`` cases are other forms uplc used to read; the
``ACCEPTED`` cases are the plutus-core forms of the same constants.

``tests/oracle/record_textual_syntax.py`` records what the Haskell ``uplc
print`` does with each into ``tests/golden/textual_syntax_1.71.0.0.golden.json``.
"""

#: name -> program text. Haskell's parser rejects every one of these.
REJECTED = {
    "caret_list_type": "(program 1.0.0 (con list<integer> [1, 2]))",
    "caret_list_type_empty": "(program 1.0.0 (con list<integer> []))",
    "caret_array_type": "(program 1.1.0 (con array<integer> [1, 2]))",
    "caret_pair_type": "(program 1.0.0 (con pair<integer, bool> [1, True]))",
    "caret_nested_type": "(program 1.0.0 (con list<pair<integer, data>> []))",
    "pair_value_in_brackets": "(program 1.0.0 (con (pair integer bool) [1, True]))",
    "nested_pair_value_in_brackets": "(program 1.0.0 (con (list (pair integer integer)) [[1, 2]]))",
    "data_as_cbor_hex": "(program 1.0.0 (con data #01))",
    "data_as_cbor_hex_in_list": "(program 1.0.0 (con (list data) [#01]))",
    "list_without_commas": "(program 1.0.0 (con (list integer) [1 2]))",
    "array_without_commas": "(program 1.1.0 (con (array integer) [1 2]))",
    "list_trailing_comma": "(program 1.0.0 (con (list integer) [1, 2,]))",
    "data_list_trailing_comma": "(program 1.0.0 (con data (List [I 1, ])))",
    "data_constr_trailing_comma": "(program 1.0.0 (con data (Constr 0 [I 1, ])))",
    # A constant value that does not fit its type (``constantOf``), and a
    # constr tag that is not a ``Lex.decimal`` (constrTerm,
    # UntypedPlutusCore/Parser.hs). uplc used ``assert`` for these, which
    # ``python -O`` removes.
    "integer_value_bool": "(program 1.0.0 (con integer True))",
    "bool_value_integer": "(program 1.0.0 (con bool 1))",
    "unit_value_integer": "(program 1.0.0 (con unit 1))",
    "bytestring_value_integer": "(program 1.0.0 (con bytestring 1))",
    "string_value_integer": "(program 1.0.0 (con string 1))",
    "list_value_integer": "(program 1.0.0 (con (list integer) 1))",
    "array_value_integer": "(program 1.1.0 (con (array integer) 1))",
    "bls12_381_g1_value_integer": "(program 1.0.0 (con bls12_381_G1_element 1))",
    "bls12_381_g2_value_integer": "(program 1.0.0 (con bls12_381_G2_element 1))",
    "data_map_without_pairs": "(program 1.0.0 (con data (Map [I 1])))",
    "constr_tag_bool": "(program 1.1.0 (constr True))",
    "constr_tag_bytestring": "(program 1.1.0 (constr #00))",
    "constr_tag_plus_sign": "(program 1.1.0 (constr +1))",
    # Lex.decimal reads ASCII digits only; Python's \d matches any Unicode digit.
    "integer_unicode_digit": "(program 1.0.0 (con integer \u0663))",
    "constr_tag_unicode_digit": "(program 1.1.0 (constr \u0663))",
    "version_unicode_digit": "(program \u0661.0.0 (con integer 1))",
    "bytestring_unicode_digit": "(program 1.0.0 (con bytestring #\u0661\u0661))",
}

#: name -> program text. Haskell's parser accepts every one of these.
ACCEPTED = {
    "list": "(program 1.0.0 (con (list integer) [1, 2]))",
    "list_empty": "(program 1.0.0 (con (list integer) []))",
    "list_no_spaces": "(program 1.0.0 (con (list integer) [1,2]))",
    "array": "(program 1.1.0 (con (array integer) [1, 2]))",
    "pair": "(program 1.0.0 (con (pair integer bool) (1, True)))",
    "data": "(program 1.0.0 (con data (Constr 0 [I 1, B #00, List [], Map [(I 1, B #)]])))",
    "list_of_data": "(program 1.0.0 (con (list data) [I 1, B #01]))",
    "nested": "(program 1.0.0 (con (list (pair integer (list data))) [(1, [I 1, Constr 0 [Map [(I 1, B #)]]])]))",
    "list_of_pairs": "(program 1.0.0 (con (list (pair integer integer)) [(1, 2), (3, 4)]))",
    "array_of_lists": "(program 1.1.0 (con (array (list integer)) [[1], [], [2, 3]]))",
    "constr_with_fields": "(program 1.1.0 (constr 1 (con integer 2) (con unit ())))",
}
