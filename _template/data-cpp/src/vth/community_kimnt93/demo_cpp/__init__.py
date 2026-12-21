"""`kimnt93-demo-cpp`: daily bars of one vendor, each bar checked in C++ (Spec 41 section 2.1).

A source plans a request into chunks (`plan`) and reads one chunk (`fetch`). The core calls them,
builds the polars DataFrame of the dataset format (`datetime` = the bar end in UTC, `symbol`,
`open`, `high`, `low`, `close`, `volume`), sorts it and writes the dataset; a source never writes
a file. The network is `self.http` only: it retries, spaces requests, checks cancel and refuses a
host the manifest does not name. The C++ code opens no connection.

The compiled module `_native` (native/, built by scikit-build-core into the wheel) checks each bar
the vendor sends and the source drops a malformed one. Run from the source folder, as the checker's
contract step and the tests do, the module is not built: the same function in Python
(`_valid_bar`) stands in, and the tests hold the two to the same answers.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime

from vector_trading.extensions.contracts import Bar, Chunk, DownloadRequest, Market, Source

__all__ = ["NATIVE", "VendorSource", "valid_bar"]

#: The vendor's address; the same host is in `[tool.vth] hosts`.
BASE = "https://api.vendor.example"


def _valid_bar(open_: float, high: float, low: float, close: float, volume: float) -> bool:
    """native/bars.cpp `valid_bar` in Python."""
    if not all(math.isfinite(v) for v in (open_, high, low, close, volume)):
        return False
    if low <= 0 or volume < 0:
        return False
    return low <= open_ <= high and low <= close <= high


valid_bar: Callable[[float, float, float, float, float], bool]
try:
    from ._native import valid_bar
except ImportError:  # the source folder: nothing is built there
    valid_bar = _valid_bar
    NATIVE = False
else:
    NATIVE = True


class VendorSource(Source):
    """Daily bars of one market, read from a vendor that answers JSON."""

    id = "kimnt93-demo-cpp"  # lower-case letters, digits and hyphens; not a built-in id
    name = "Demo cpp"
    description = "Daily bars of one vendor, one market, each bar checked in C++."
    notes = ("A template: it reads a vendor that does not exist. Point BASE at yours.",)
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)
    #: The hosts `self.http` may reach, the same list as `[tool.vth] hosts`; it reaches no other.
    hosts = ("api.vendor.example",)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        """One chunk per symbol; split a long range here if the vendor caps the rows."""
        self.check(request)
        return [Chunk(symbol, request.start, request.end) for symbol in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        """The well-formed bars of one chunk. `Bar.end` is the END of the bar, in UTC,
        timezone-aware."""
        rows = self.http.get_json(
            f"{BASE}/v1/bars",
            {
                "symbol": chunk.symbol,
                "interval": request.interval,
                "start": int(chunk.start.timestamp()),
                "end": int(chunk.end.timestamp()),
            },
        )
        bars = [
            Bar(
                datetime.fromtimestamp(row["end"], UTC),
                float(row["open"]),
                float(row["high"]),
                float(row["low"]),
                float(row["close"]),
                float(row["volume"]),
            )
            for row in rows
        ]
        return [b for b in bars if valid_bar(b.open, b.high, b.low, b.close, b.volume)]
