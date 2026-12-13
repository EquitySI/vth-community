"""Bybit against mocked transports (no network)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from vector_trading.errors import ConfigError
from vector_trading.extensions.testing import check_source
from vector_trading.services import downloads, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source, register_source
from vector_trading.services.sources.base import DownloadRequest

from vth_data_bybit import BybitSource

register_source(BybitSource)

NOW = datetime.now(UTC)


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def bybit_handler(calls: list[str] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        if calls is not None:
            calls.append(f"{path}?{request.url.query.decode()}")
        if path == "/v5/market/instruments-info":
            cat = params["category"]
            cursor = params.get("cursor", "")
            if cat == "spot":
                return httpx.Response(
                    200,
                    json={
                        "retCode": 0,
                        "result": {
                            "list": [
                                {
                                    "symbol": "BTCUSDT",
                                    "baseCoin": "BTC",
                                    "quoteCoin": "USDT",
                                    "status": "Trading",
                                },
                                {
                                    "symbol": "ETHUSDC",
                                    "baseCoin": "ETH",
                                    "quoteCoin": "USDC",
                                    "status": "Trading",
                                },
                            ],
                            "nextPageCursor": "",
                        },
                    },
                )
            if not cursor:
                return httpx.Response(
                    200,
                    json={
                        "retCode": 0,
                        "result": {
                            "list": [
                                {
                                    "symbol": "SOLUSDT",
                                    "baseCoin": "SOL",
                                    "quoteCoin": "USDT",
                                    "contractType": "LinearPerpetual",
                                    "status": "Trading",
                                },
                                {
                                    "symbol": "BTCUSDT-28MAR25",
                                    "baseCoin": "BTC",
                                    "quoteCoin": "USDT",
                                    "contractType": "LinearFutures",
                                    "status": "Trading",
                                },
                            ],
                            "nextPageCursor": "page2",
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "result": {
                        "list": [
                            {
                                "symbol": "BTCUSDT",
                                "baseCoin": "BTC",
                                "quoteCoin": "USDT",
                                "contractType": "LinearPerpetual",
                                "status": "Trading",
                            }
                        ],
                        "nextPageCursor": "",
                    },
                },
            )
        if path == "/v5/market/kline":
            if params["symbol"] == "BAD":
                return httpx.Response(
                    200, json={"retCode": 10001, "retMsg": "Not supported symbols", "result": {}}
                )
            step_ms = 60_000 if params["interval"] == "1" else 86_400_000
            start_ms = int(params["start"])
            end_ms = int(params["end"])
            limit = int(params["limit"])
            t = (start_ms + step_ms - 1) // step_ms * step_ms
            rows = []
            while t <= end_ms and len(rows) < limit:
                rows.append([str(t), "200", "205", "195", "202", "50", "10000"])
                t += step_ms
            rows.reverse()  # Bybit returns reverse-chronological
            return httpx.Response(
                200, json={"retCode": 0, "result": {"symbol": params["symbol"], "list": rows}}
            )
        if path == "/v5/market/tickers":
            return httpx.Response(
                200,
                json={
                    "retCode": 0,
                    "time": 1710000000000,
                    "result": {
                        "list": [
                            {
                                "symbol": "BTCUSDT",
                                "lastPrice": "68000",
                                "price24hPcnt": "0.025",
                                "turnover24h": "900000000",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404)

    return handler


def test_bybit_symbols_cursor_pagination_bar_end_and_quotes() -> None:
    source = get_source("bybit", mock_http(bybit_handler()))
    spot = source.market("spot-usdt")
    perp = source.market("perp-usdt")
    assert [s.symbol for s in source.symbols(spot)] == ["BTCUSDT"]
    assert [s.symbol for s in source.symbols(perp)] == ["BTCUSDT", "SOLUSDT"]
    assert perp.suffix == ".PERP"

    req = DownloadRequest(
        "bybit",
        "perp-usdt",
        ["BTCUSDT"],
        "1m",
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 2, tzinfo=UTC),
    )
    chunks = source.plan(req)
    assert len(chunks) == 2
    bars = [b for c in chunks for b in source.fetch(c, req)]
    assert len(bars) == 1440
    assert bars[0].end == datetime(2024, 1, 1, 0, 1, tzinfo=UTC)
    assert bars[-1].end == datetime(2024, 1, 2, 0, 0, tzinfo=UTC)

    # Forming bar beyond now+1s is excluded
    future_req = DownloadRequest(
        "bybit", "spot-usdt", ["BTCUSDT"], "1d", NOW - timedelta(days=2), NOW + timedelta(days=2)
    )
    future_bars = source.fetch(source.plan(future_req)[0], future_req)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in future_bars)

    quotes = source.quotes(perp, ["BTCUSDT"])
    assert len(quotes) == 1
    assert quotes[0].price == 68000.0
    assert quotes[0].change_pct == pytest.approx(2.5)
    assert quotes[0].volume == 900000000.0

    bad_req = DownloadRequest("bybit", "spot-usdt", ["BAD"], "1d", NOW - timedelta(days=3), NOW)
    with pytest.raises(ConfigError, match="Not supported symbols"):
        source.fetch(source.plan(bad_req)[0], bad_req)


def test_bybit_download_writes_parquet_and_ingests_perp_suffix(settings: Settings) -> None:
    result = downloads.run_download(
        settings,
        {
            "source": "bybit",
            "market": "perp-usdt",
            "symbols": ["BTCUSDT"],
            "interval": "1d",
            "start": (NOW - timedelta(days=5)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "bybit_perp",
        },
        http=mock_http(bybit_handler()),
    )
    assert result["rows"] >= 1
    frame = pl.read_parquet(settings.data_dir / "bybit_perp.parquet")
    assert frame["symbol"].unique().to_list() == ["BTCUSDT"]
    series = {
        (s["source"], s["market"], s["instrument"]) for s in ohlcv.catalog(settings)["series"]
    }
    assert ("bybit", "perp-usdt", "BTCUSDT.PERP") in series


def test_the_source_writes_the_dataset_format() -> None:
    """``check_source`` runs ``load`` over a mocked vendor and checks the frame (Spec 41 section 6):
    the columns and types, sorted, unique, positive prices, ``low <= open, close <= high``."""
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    millis = [int((midnight - timedelta(days=n)).timestamp()) * 1000 for n in (3, 2, 1)]

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [[str(ms), "1", "2", "0.5", "1.5", "10", "15"] for ms in millis[::-1]]
        return httpx.Response(200, json={"retCode": 0, "result": {"list": rows}})

    request = DownloadRequest(
        BybitSource.id, "spot-usdt", ["BTCUSDT"], "1d", midnight - timedelta(days=5), midnight
    )
    check_source(BybitSource, http=mock_http(handler), request=request)
