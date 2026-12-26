"""``PlutusTx.AssocMap.Map``: an association list, as the ledger-API types use it.

Port of ``newtype Map k v = Map {unMap :: [(k, v)]}`` and its ``ToData`` and
``FromData`` instances (plutus-tx 1.71.0.0, commit ``261766ad``,
``plutus-tx/src/PlutusTx/AssocMap.hs``:87, 101, 117).

* ``toBuiltinData (Map es) = mkMap [(toBuiltinData k, toBuiltinData v) | (k, v) <- es]``:
  the entries in stored order, duplicates kept (AssocMap.hs:101).
* ``fromBuiltinData`` accepts only a ``Map`` ``Data`` and decodes every key
  and value; it does no deduplication and no reordering (AssocMap.hs:112-117).

Equality here is structural (same entries, same order). Haskell's
``Haskell.Eq (Map k v)`` compares ``Data.Map.fromList`` of both sides
(AssocMap.hs:91), which ignores order and keeps the last duplicate. What a
script sees is ``toData``, which keeps order and duplicates, so the structural
equality is the one that matches the bytes; see
``docs/divergences-ledger-api-types.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, Iterable, Iterator, Optional, Tuple, TypeVar

from ..ast import PlutusData, PlutusMap
from .is_data import NoParse, parse

__all__ = ["Map"]

K = TypeVar("K")
V = TypeVar("V")


@dataclass(frozen=True)
class Map(Generic[K, V]):
    """``PlutusTx.AssocMap.Map k v`` (AssocMap.hs:87): ``un_map`` is ``unMap``, in order."""

    un_map: Tuple[Tuple[K, V], ...]

    def __init__(self, un_map: Iterable[Tuple[K, V]] = ()) -> None:
        object.__setattr__(self, "un_map", tuple((k, v) for k, v in un_map))

    def __iter__(self) -> Iterator[Tuple[K, V]]:
        return iter(self.un_map)

    def __len__(self) -> int:
        return len(self.un_map)

    def to_data(
        self,
        enc_k: Callable[[K], PlutusData],
        enc_v: Callable[[V], PlutusData],
    ) -> PlutusData:
        """``ToData (Map k v)`` (AssocMap.hs:101)."""
        return PlutusMap(tuple((enc_k(k), enc_v(v)) for k, v in self.un_map))

    @staticmethod
    def _from_data(
        d: PlutusData,
        dec_k: Callable[[PlutusData], K],
        dec_v: Callable[[PlutusData], V],
    ) -> "Map[K, V]":
        """``FromData (Map k v)`` (AssocMap.hs:117); raises :class:`NoParse`."""
        if not isinstance(d, PlutusMap):
            raise NoParse
        return Map((dec_k(k), dec_v(v)) for k, v in d.value)

    @staticmethod
    def from_data(
        d: PlutusData,
        dec_k: Callable[[PlutusData], K],
        dec_v: Callable[[PlutusData], V],
    ) -> "Optional[Map[K, V]]":
        """``fromBuiltinData``: the map, or ``None``. ``dec_k``/``dec_v`` raise ``NoParse``."""
        return parse(lambda x: Map._from_data(x, dec_k, dec_v), d)
