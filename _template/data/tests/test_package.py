"""The conformance test of the template: it runs offline, over a transport the test builds."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from vector_trading.extensions.contracts import DownloadRequest, Http
from vector_trading.extensions.testing import check_source

from vth_data_example import TemplateSource

DAY = 86400


def vendor(request: httpx.Request) -> httpx.Response:
    """A stand-in for the vendor: two closed daily bars at the start of the range asked for."""
    start = int(request.url.params["start"])
    rows = [
        {"end": start + DAY * n, "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}
        for n in (1, 2)
    ]
    return httpx.Response(200, json=rows)


def test_the_source_meets_the_contract() -> None:
    check_source(TemplateSource)


def test_load_returns_the_dataset_format() -> None:
    end = datetime(2024, 1, 10, tzinfo=UTC)
    request = DownloadRequest("example", "spot", ["BTCUSD"], "1d", end - timedelta(days=5), end)
    http = Http(transport=httpx.MockTransport(vendor), retries=0)
    check_source(TemplateSource, http=http, request=request)  # runs load and checks the frame
    frame = TemplateSource(http).load(request)
    assert frame.height == 2
    assert frame["symbol"].to_list() == ["BTCUSD", "BTCUSD"]
