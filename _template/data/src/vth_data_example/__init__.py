"""A data source for vth, written from the template (Spec 41 section 2.1).

A source plans a request into chunks (`plan`) and reads one chunk (`fetch`). The core calls them,
sorts and cleans the bars and writes the dataset; a source never writes a file. The network is
`self.http` only: it retries, spaces requests and checks cancel.

Rename: replace `example` by your name in `pyproject.toml`, in this file's `id` and in
`tests/test_package.py`, and rename this folder to `vth_data_<your name>`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from vector_trading.extensions.contracts import Bar, Chunk, DownloadRequest, Market, Source

__all__ = ["TemplateSource"]

__version__ = "0.1.0"

#: The vendor's address. It never resolves: put the real one here and in `[tool.vth] hosts`.
BASE = "https://api.vendor.invalid"


class TemplateSource(Source):
    """Daily bars of one market, read from a vendor that answers JSON."""

    id = "example"  # lower-case letters, digits and hyphens; a built-in id is refused
    name = "Example vendor"
    description = "The template of a data source: one market, daily bars."
    notes = ("A template: it reads a vendor that does not exist. Point BASE at yours.",)
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)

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
