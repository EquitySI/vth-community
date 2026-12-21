"""`your-login-my-dataset`: daily bars of one vendor (Spec 41 section 2.1).

A source plans a request into chunks (`plan`) and reads one chunk (`fetch`). The core calls them,
builds the polars DataFrame of the dataset format (`datetime` = the bar end in UTC, `symbol`,
`open`, `high`, `low`, `close`, `volume`), sorts it and writes the dataset; a source never writes
a file. The network is `self.http` only: it retries, spaces requests, checks cancel and refuses a
host the manifest does not name.
"""

from __future__ import annotations

from datetime import UTC, datetime

from vector_trading.extensions.contracts import Bar, Chunk, DownloadRequest, Market, Source

__all__ = ["VendorSource"]

#: The vendor's address; the same host is in `[tool.vth] hosts`.
BASE = "https://api.vendor.example"


class VendorSource(Source):
    """Daily bars of one market, read from a vendor that answers JSON."""

    id = "your-login-my-dataset"  # lower-case letters, digits and hyphens; not a built-in id
    name = "My dataset"
    description = "Daily bars of one vendor, one market."
    notes = ("A template: it reads a vendor that does not exist. Point BASE at yours.",)
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)
    #: The hosts `self.http` may reach, the same list as `[tool.vth] hosts`; it reaches no other.
    hosts = ("api.vendor.example",)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        """One chunk per symbol; split a long range here if the vendor caps the rows."""
        self.check(request)
        return [Chunk(symbol, request.start, request.end) for symbol in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        """The bars of one chunk. `Bar.end` is the END of the bar, in UTC, timezone-aware."""
        rows = self.http.get_json(
            f"{BASE}/v1/bars",
            {
                "symbol": chunk.symbol,
                "interval": request.interval,
                "start": int(chunk.start.timestamp()),
                "end": int(chunk.end.timestamp()),
            },
        )
        return [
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
