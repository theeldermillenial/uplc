"""``PlutusLedgerApi.V1.Time`` (plutus-ledger-api 1.71.0.0, ``src/PlutusLedgerApi/V1/Time.hs``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ...ast import PlutusData
from ..is_data import IsData, integer_from_data, integer_to_data, parse
from .interval import Interval

__all__ = ["POSIXTime", "POSIXTimeRange", "posix_time_range_from_data"]


@dataclass(frozen=True)
class POSIXTime(IsData):
    """``newtype POSIXTime = POSIXTime {getPOSIXTime :: Integer}`` (Time.hs:62).

    Milliseconds since the Unix epoch; ``ToData``/``FromData`` derived through
    the newtype (an ``I``).
    """

    get_posix_time: int

    def to_data(self) -> PlutusData:
        return integer_to_data(self.get_posix_time)

    @classmethod
    def _from_data(cls, d: PlutusData) -> "POSIXTime":
        return cls(integer_from_data(d))


#: ``type POSIXTimeRange = Interval POSIXTime`` (Time.hs:88).
POSIXTimeRange = Interval


def posix_time_range_from_data(d: PlutusData) -> Optional[Interval]:
    """``fromBuiltinData @POSIXTimeRange``."""
    return parse(lambda x: Interval._from_data(x, POSIXTime._from_data), d)
