"""OKX against mocked transports (no network)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from vector_trading.errors import ConfigError
from vector_trading.extensions.testing import check_source
from vector_trading.services import downloads
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source, register_source
from vector_trading.services.sources.base import DownloadRequest

from vth_data_okx import OkxSource

register_source(OkxSource)

NOW = datetime.now(UTC)


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def okx_handler(calls: list[str] | None = None, *, empty_history: bool = False) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if calls is not None:
            calls.append(f"{path}?{request.url.query.decode()}")
        params = request.url.params
        if path == "/api/v5/public/instruments":
            inst_type = params["instType"]
            if inst_type == "SPOT":
                return httpx.Response(
                    200,
                    json={
                        "code": "0",
                        "data": [
                            {
                                "instId": "ETH-USDT",
                                "baseCcy": "ETH",
                                "quoteCcy": "USDT",
                                "state": "live",
                            },
                            {
                                "instId": "BTC-USDT",
                                "baseCcy": "BTC",
                                "quoteCcy": "USDT",
                                "state": "live",
                            },
                            {
                                "instId": "BTC-EUR",
                                "baseCcy": "BTC",
                                "quoteCcy": "EUR",
                                "state": "live",
                            },
                            {
                                "instId": "DEAD-USDT",
                                "baseCcy": "DEAD",
                                "quoteCcy": "USDT",
                                "state": "suspend",
                            },
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "instId": "BTC-USDT-SWAP",
                            "ctValCcy": "BTC",
                            "settleCcy": "USDT",
                            "ctType": "linear",
                            "state": "live",
                        },
                        {
                            "instId": "BTC-USD-SWAP",
                            "ctValCcy": "USD",
                            "settleCcy": "BTC",
                            "ctType": "inverse",
                            "state": "live",
                        },
                    ],
                },
            )
        if path in ("/api/v5/market/history-candles", "/api/v5/market/candles"):
            inst_id = params["instId"]
            if inst_id == "BAD-USDT":
                return httpx.Response(
                    200, json={"code": "51001", "msg": "Instrument ID does not exist", "data": []}
                )
            if path == "/api/v5/market/history-candles" and empty_history:
                return httpx.Response(200, json={"code": "0", "data": []})
            bar = params["bar"]
            step_ms = 60_000 if bar == "1m" else 86_400_000
            after_ms = int(params["after"])
            limit = int(params["limit"])
            # Include one still-forming bar when after_ms is near NOW
            t0 = (after_ms // step_ms - 3) * step_ms
            rows = []
            for i in range(4):
                ts = t0 + i * step_ms
                if ts < after_ms:
                    rows.append([str(ts), "100", "105", "95", "102", "1000", "10.5", "1050", "1"])
            rows.reverse()  # OKX returns reverse-chronological
            return httpx.Response(200, json={"code": "0", "data": rows[:limit]})
        if path == "/api/v5/market/tickers":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "instId": "BTC-USDT",
                            "last": "55000",
                            "open24h": "50000",
                            "volCcy24h": "123456789",
                            "ts": "1710000000000",
                        },
                        {
                            "instId": "SOL-USDT",
                            "last": "150",
                            "open24h": "150",
                            "volCcy24h": "500000",
                            "ts": "1710000000000",
                        },
                    ],
                },
            )
        return httpx.Response(404)

    return handler


def test_okx_symbols_pagination_bar_end_and_recent_fallback() -> None:
    source = get_source("okx", mock_http(okx_handler()))
    spot = source.market("spot-usdt")
    perp = source.market("perp-usdt")
    assert [s.symbol for s in source.symbols(spot)] == ["BTC-USDT", "ETH-USDT"]
    assert [s.symbol for s in source.symbols(spot, group="MAJORS", query="eth")] == ["ETH-USDT"]
    assert [s.symbol for s in source.symbols(perp)] == ["BTC-USDT-SWAP"]

    start = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
    end = datetime(2024, 1, 1, 4, 10, tzinfo=UTC)  # 250 minutes -> 3 chunks of 100
    req = DownloadRequest("okx", "spot-usdt", ["BTC-USDT"], "1m", start, end)
    chunks = source.plan(req)
    assert len(chunks) == 3

    bars = source.fetch(chunks[0], req)
    assert [b.end for b in bars] == sorted(b.end for b in bars)
    assert bars[-1].end == chunks[0].start + timedelta(minutes=100)
    assert bars[-1].volume == 1000.0  # spot uses row[5]

    swap_req = DownloadRequest("okx", "perp-usdt", ["BTC-USDT-SWAP"], "1m", start, end)
    swap_bars = source.fetch(source.plan(swap_req)[0], swap_req)
    assert swap_bars[-1].volume == 10.5  # SWAP uses row[6] (base-coin volCcy)

    # Daily bars use 1Dutc and UTC bar end
    calls: list[str] = []
    recent_src = get_source("okx", mock_http(okx_handler(calls, empty_history=True)))
    recent_req = DownloadRequest(
        "okx", "spot-usdt", ["BTC-USDT"], "1d", NOW - timedelta(days=5), NOW + timedelta(days=2)
    )
    recent_bars = recent_src.fetch(recent_src.plan(recent_req)[0], recent_req)
    assert any("/api/v5/market/history-candles" in c for c in calls)
    assert any("/api/v5/market/candles" in c for c in calls)
    assert any("bar=1Dutc" in c for c in calls)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in recent_bars)

    bad_req = DownloadRequest(
        "okx", "spot-usdt", ["BAD-USDT"], "1d", start, start + timedelta(days=2)
    )
    with pytest.raises(ConfigError, match="Instrument ID does not exist"):
        source.fetch(source.plan(bad_req)[0], bad_req)


def test_okx_quotes() -> None:
    source = get_source("okx", mock_http(okx_handler()))
    quotes = source.quotes(source.market("spot-usdt"), ["btc-usdt"])
    assert len(quotes) == 1
    assert quotes[0].symbol == "BTC-USDT"
    assert quotes[0].price == 55000.0
    assert quotes[0].change_pct == pytest.approx(10.0)
    assert quotes[0].volume == 123456789.0


def test_okx_clips_out_of_window_bars_and_swap_uses_base_volume(
    settings: Settings,
) -> None:
    day_s = 86400

    def okx_full_limit(request: httpx.Request) -> httpx.Response:
        after_s = int(request.url.params["after"]) // 1000
        limit = int(request.url.params["limit"])
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    [
                        str((after_s - k * day_s) * 1000),
                        "1",
                        "2",
                        "0.5",
                        "1.5",
                        "1000",
                        "10",
                        "15",
                        "1",
                    ]
                    for k in range(1, limit + 1)
                ],
            },
        )

    downloads.run_download(
        settings,
        {
            "source": "okx",
            "market": "perp-usdt",
            "symbols": ["BTC-USDT-SWAP"],
            "interval": "1d",
            "start": "2024-01-01",
            "end": "2024-01-04",
            "dataset_id": "okx_clip",
        },
        http=mock_http(okx_full_limit),
    )
    okx_df = pl.read_parquet(settings.data_dir / "okx_clip.parquet")
    assert okx_df.height == 3
    assert okx_df["datetime"].min() == datetime(2024, 1, 2, tzinfo=UTC)
    assert okx_df["datetime"].max() == datetime(2024, 1, 4, tzinfo=UTC)
    assert okx_df["volume"].to_list() == [10.0, 10.0, 10.0]


def test_the_source_writes_the_dataset_format() -> None:
    """``check_source`` runs ``load`` over a mocked vendor and checks the frame (Spec 41 section 6):
    the columns and types, sorted, unique, positive prices, ``low <= open, close <= high``."""
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    millis = [int((midnight - timedelta(days=n)).timestamp()) * 1000 for n in (3, 2, 1)]

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [[str(ms), "1", "2", "0.5", "1.5", "10", "10", "15", "1"] for ms in millis[::-1]]
        return httpx.Response(200, json={"code": "0", "data": rows})

    request = DownloadRequest(
        OkxSource.id, "spot-usdt", ["BTC-USDT"], "1d", midnight - timedelta(days=5), midnight
    )
    check_source(OkxSource, http=mock_http(handler), request=request)
