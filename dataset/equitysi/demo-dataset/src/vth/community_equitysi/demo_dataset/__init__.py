"""`equitysi-demo-dataset`: a data source that reaches no host (Spec 41 section 2.1).

It shows the two calls of a source with nothing in the way: `plan` cuts a request into one chunk
per symbol, and `fetch` returns the daily bars of a chunk. The bars are made up: a path derived
from the symbol's name, the same on every machine and every run. Nothing is downloaded and
nothing is sent. A dataset package names at least one host, so the manifest names
`data.demo.invalid`, a reserved name that never resolves; no code asks for it.

A real source reads its vendor through `self.http` in `fetch` (see `_template/dataset`).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from vector_trading.extensions.contracts import Bar, Chunk, DownloadRequest, Market, Source

__all__ = ["DemoSource"]

_DAY = timedelta(days=1)


def _step(symbol: str, day: datetime) -> float:
    """A move in [-1, 1) of the symbol on one day, from a hash: no clock, no randomness."""
    digest = hashlib.sha256(f"{symbol}:{day.date().isoformat()}".encode()).digest()
    return int.from_bytes(digest[:4], "big") / 2**31 - 1.0


def _first_close(symbol: str) -> float:
    digest = hashlib.sha256(symbol.encode()).digest()
    return 50.0 + int.from_bytes(digest[:2], "big") % 150


class DemoSource(Source):
    """Daily bars of made-up symbols, computed on the machine."""

    id = "equitysi-demo-dataset"
    name = "Demo dataset"
    description = "Made-up daily bars, computed on your machine: an example of a data source."
    notes = (
        "Every bar is made up: never trade or backtest a decision on it.",
        "It reaches no host and sends nothing.",
    )
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)
    #: The hosts `self.http` may reach, the same list as `[tool.vth] hosts`: a reserved name that
    #: never resolves, and `fetch` asks it nothing.
    hosts = ("data.demo.invalid",)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        """One chunk per symbol."""
        self.check(request)
        return [Chunk(symbol, request.start, request.end) for symbol in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        """The daily bars that end inside the chunk. `Bar.end` is the END of the bar, in UTC."""
        start = chunk.start.astimezone(UTC)
        end = chunk.end.astimezone(UTC)
        day = datetime(2020, 1, 1, tzinfo=UTC)
        close = _first_close(chunk.symbol)
        bars: list[Bar] = []
        while day < end:
            step = _step(chunk.symbol, day)
            opened = close
            close = round(max(1.0, opened * (1 + step / 50)), 4)
            day += _DAY
            if day > start:
                high = round(max(opened, close) * 1.005, 4)
                low = round(min(opened, close) * 0.995, 4)
                volume = round(1000 * (1.5 + step), 2)
                bars.append(Bar(day, opened, high, low, close, volume))
        return bars
