# Ported from SteelSwap/vibe-node (#182,
# packages/vibe-cardano/tests/plutus/core/test_data_depth.py and
# test_data_golden.py@d537438); released under the MIT licence by the
# copyright holder for inclusion in uplc. The expected values come from
# IntersectMBO/plutus 1.71.0.0 (Apache-2.0): DataStability.hs is vendored under
# tests/plutus_sources/1.71.0.0 and golden/data_oracle_1.71.0.0.json records
# the Haskell ``uplc`` executable's answers.
"""``PlutusCore.Data`` CBOR in :mod:`uplc.data_codec` against Haskell.

Every expectation here comes from Haskell, never from uplc:

* plutus-core ``test/CBOR/DataStability.hs``: pairs of encodings and the
  ``Data`` both must decode to, read from the vendored source;
* ``golden/data_oracle_1.71.0.0.json``: the plutus 1.71.0.0 ``uplc``
  executable's answers for the boundary cases of :mod:`data_oracle_cases`.

Haskell's ``decodeData``/``encodeData``/derived ``Eq`` have no depth limit, so
the depth tests push far past Python's recursion limit on every entry point.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from uplc.ast import (
    PlutusByteString,
    PlutusConstr,
    PlutusInteger,
    PlutusList,
    PlutusMap,
    data_from_cbor,
    plutus_cbor_dumps,
)
from uplc.data_codec import (
    DataDecodeError,
    decode_data,
    decode_data_at,
    encode_data,
    memory_usage,
)

from .data_oracle_cases import (
    DECODE_CASES,
    ENCODE_CASES,
    MEMORY_BASELINE_USAGE,
    uplc_decode_answer,
    uplc_encode_answer,
)
from .haskell_data import data_stability_vectors

HERE = Path(__file__).resolve().parent
DATA_STABILITY = (
    HERE / "plutus_sources/1.71.0.0/plutus-core/plutus-core/test/CBOR/DataStability.hs"
)
ORACLE_GOLDEN = HERE / "golden/data_oracle_1.71.0.0.json"
DEPTH = 200_000
I = PlutusInteger


def test_data_stability_vectors():
    """Both encodings of each ``testData`` entry decode to the Haskell value (DataStability.hs).

    The second encoding of each pair is today's ``encodeData`` output (indefinite
    non-empty lists), so re-encoding the expected value must reproduce it byte
    for byte.
    """
    vectors = data_stability_vectors(DATA_STABILITY)
    assert len(vectors) >= 9
    for v in vectors:
        assert decode_data(v.cbor_old) == v.expected, v.name
        assert decode_data(v.cbor_new) == v.expected, v.name
        assert encode_data(v.expected) == v.cbor_new, v.name
        assert plutus_cbor_dumps(v.expected) == v.cbor_new, v.name
        assert data_from_cbor(v.cbor_old) == v.expected, v.name


@pytest.fixture(scope="module")
def oracle_golden() -> dict:
    return json.loads(ORACLE_GOLDEN.read_text())


@pytest.mark.parametrize("case", DECODE_CASES, ids=lambda c: c.name)
def test_decode_boundaries_match_recorded_oracle(case, oracle_golden):
    """Accept/reject and the decoded value agree with ``uplc`` 1.71 on each boundary case."""
    assert uplc_decode_answer(case) == oracle_golden["decode"][case.name]


@pytest.mark.parametrize("case", ENCODE_CASES, ids=lambda c: c.name)
def test_encode_boundaries_match_recorded_oracle(case, oracle_golden):
    """``encode_data`` equals the ``serialiseData`` builtin of ``uplc`` 1.71 byte for byte."""
    assert uplc_encode_answer(case) == oracle_golden["encode"][case.name]


@pytest.mark.parametrize("case", ENCODE_CASES, ids=lambda c: c.name)
def test_memory_usage_matches_recorded_oracle(case, oracle_golden):
    """``memory_usage`` equals Haskell's ``memoryUsage``, read off ``equalsData`` CPU budgets.

    ``equalsData`` costs ``intercept + slope * min(size a, size b)``; with the
    same value on both sides, the CPU difference to ``I 0`` (size 5) divided
    by the slope is the size difference.
    """
    mem = oracle_golden["memory"]
    delta = mem["cpu"][case.name] - mem["baseline_cpu"]
    slope = mem["equalsData_cpu_slope"]
    assert delta % slope == 0
    assert memory_usage(case.build()) == MEMORY_BASELINE_USAGE + delta // slope


def test_trailing_bytes_rejected_by_full_decode():
    """``decodeFull'`` (``makeBinaryData``) rejects leftover bytes; the prefix decode stops before them.

    cardano-ledger-core Plutus/Data.hs; the oracle's ``trailing_byte`` answer
    covers the prefix half.
    """
    with pytest.raises(DataDecodeError):
        decode_data(b"\x00\x00")
    with pytest.raises(ValueError):
        data_from_cbor(b"\x00\x00")
    assert decode_data_at(b"\x00\x00") == (decode_data(b"\x00"), 1)
    assert decode_data_at(b"\xff\x82\x00\x01\xff", 1)[1] == 4


def test_duplicate_map_keys_are_kept():
    """``Map [(k, v)]`` is a list of pairs in Haskell: duplicates survive a round trip (uplc#35)."""
    raw = bytes.fromhex("a3010201030002")
    d = data_from_cbor(raw)
    assert isinstance(d, PlutusMap)
    assert d.value == ((I(1), I(2)), (I(1), I(3)), (I(0), I(2)))
    assert plutus_cbor_dumps(d) == raw


@pytest.mark.parametrize(
    "wrap",
    [
        lambda d: PlutusList([d]),
        lambda d: PlutusConstr(0, [d]),
        lambda d: PlutusConstr(200, [I(1), d]),
        lambda d: PlutusMap(((d, I(0)),)),
    ],
    ids=["list", "constr", "constr102", "map_key"],
)
def test_deep_values_round_the_codec_without_recursion(wrap):
    assert DEPTH > 100 * sys.getrecursionlimit()
    d = I(0)
    for _ in range(DEPTH):
        d = wrap(d)
    raw = encode_data(d)
    back = decode_data(raw)
    assert back == d
    assert hash(back) == hash(d)
    assert memory_usage(back) > 4 * DEPTH
    assert back != wrap(d)


def test_byte_strings_over_64_bytes_are_chunked():
    raw = encode_data(PlutusByteString(b"\xab" * 65))
    assert raw == bytes.fromhex("5f5840" + "ab" * 64 + "41ab" + "ff")
