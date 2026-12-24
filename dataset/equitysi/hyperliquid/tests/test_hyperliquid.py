"""Hyperliquid against mocked transports (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.extensions.testing import check_source
from vector_trading.services import downloads
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source, register_source
from vector_trading.services.sources.base import DownloadRequest

from vth_data_hyperliquid import HyperliquidSource

register_source(HyperliquidSource)

NOW = datetime.now(UTC)


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def hyperliquid_handler(
    requests_seen: list[dict[str, Any]] | None = None, *, rate_limit_once: bool = False
) -> Any:
    attempts = {"candles": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/info"
        body = json.loads(request.content.decode())
        if requests_seen is not None:
            requests_seen.append(body)
        req_type = body["type"]
        if req_type == "meta":
            return httpx.Response(
                200,
                json={
                    "universe": [
                        {"name": "ETH", "szDecimals": 4, "maxLeverage": 50},
                        {"name": "BTC", "szDecimals": 5, "maxLeverage": 50},
                        {"name": "DEAD", "szDecimals": 2, "isDelisted": True},
                    ]
                },
            )
        if req_type == "spotMeta":
            return httpx.Response(
                200,
                json={
                    "tokens": [
                        {"name": "USDC", "index": 0},
                        {"name": "PURR", "index": 1},
                        {"name": "HYPE", "index": 150},
                    ],
                    "universe": [
                        {"tokens": [1, 0], "name": "PURR/USDC", "index": 0},
                        {"tokens": [150, 0], "name": "@107", "index": 107},
                    ],
                },
            )
        if req_type == "candleSnapshot":
            attempts["candles"] += 1
            if rate_limit_once and attempts["candles"] == 1:
                return httpx.Response(429, headers={"Retry-After": "1"})
            req = body["req"]
            step_ms = 60_000 if req["interval"] == "1m" else 86_400_000
            t0 = (int(req["startTime"]) + step_ms - 1) // step_ms * step_ms
            t1 = int(req["endTime"])
            rows = []
            t = t0
            while t <= t1 and len(rows) < 5:
                rows.append(
                    {
                        "t": t,
                        "T": t + step_ms - 1,
                        "s": req["coin"],
                        "i": req["interval"],
                        "o": "10.0",
                        "h": "11.0",
                        "l": "9.5",
                        "c": "10.5",
                        "v": "250.0",
                    }
                )
                t += step_ms
            return httpx.Response(200, json=rows)
        if req_type == "metaAndAssetCtxs":
            return httpx.Response(
                200,
                json=[
                    {"universe": [{"name": "BTC"}, {"name": "ETH"}]},
                    [
                        {"midPx": "65000.0", "prevDayPx": "62500.0", "dayNtlVlm": "500000000"},
                        {"markPx": "3200.0", "prevDayPx": "3200.0", "dayNtlVlm": "200000000"},
                    ],
                ],
            )
        if req_type == "allMids":
            return httpx.Response(200, json={"PURR/USDC": "0.25", "@107": "24.5"})
        return httpx.Response(404)

    return handler


def test_hyperliquid_perp_spot_candles_retry_and_quotes() -> None:
    seen: list[dict[str, Any]] = []
    source = get_source("hyperliquid", mock_http(hyperliquid_handler(seen, rate_limit_once=True)))
    perp = source.market("perp-usdc")
    spot = source.market("spot-usdc")

    assert [s.symbol for s in source.symbols(perp)] == ["BTC", "ETH"]
    assert [s.symbol for s in source.symbols(spot)] == ["HYPE/USDC", "PURR/USDC"]

    # Spot display symbol HYPE/USDC resolves to @107 in candleSnapshot
    spot_req = DownloadRequest(
        "hyperliquid",
        "spot-usdc",
        ["HYPE/USDC"],
        "1m",
        datetime(2024, 5, 1, 0, 0, tzinfo=UTC),
        datetime(2024, 5, 1, 0, 10, tzinfo=UTC),
    )
    bars = source.fetch(source.plan(spot_req)[0], spot_req)
    assert len(bars) == 5
    assert bars[0].end == datetime(2024, 5, 1, 0, 1, tzinfo=UTC)
    candle_calls = [r for r in seen if r["type"] == "candleSnapshot"]
    assert len(candle_calls) == 2  # retried once after 429
    assert candle_calls[-1]["req"]["coin"] == "@107"

    # Hyperliquid chunks at 5,000 bars
    big_req = DownloadRequest(
        "hyperliquid",
        "perp-usdc",
        ["BTC"],
        "1m",
        datetime(2024, 5, 1, 0, 0, tzinfo=UTC),
        datetime(2024, 5, 5, 0, 0, tzinfo=UTC),  # 5,760 minutes -> 2 chunks
    )
    assert len(source.plan(big_req)) == 2

    # Forming bar exclusion
    perp_req = DownloadRequest(
        "hyperliquid", "perp-usdc", ["BTC"], "1d", NOW - timedelta(days=1), NOW + timedelta(days=2)
    )
    perp_bars = source.fetch(source.plan(perp_req)[0], perp_req)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in perp_bars)

    perp_quotes = source.quotes(perp, ["BTC"])
    assert len(perp_quotes) == 1
    assert perp_quotes[0].price == 65000.0
    assert perp_quotes[0].change_pct == pytest.approx(4.0)

    spot_quotes = source.quotes(spot, ["HYPE/USDC", "PURR/USDC"])
    assert {q.symbol: q.price for q in spot_quotes} == {"HYPE/USDC": 24.5, "PURR/USDC": 0.25}


def test_hyperliquid_honors_cancel_token() -> None:
    from vector_trading import _core

    token = _core.CancelToken()
    token.cancel()
    source = get_source("hyperliquid", mock_http(hyperliquid_handler(), cancel=token))
    with pytest.raises(CancelledError):
        source.symbols(source.market("perp-usdc"))


def test_hyperliquid_unknown_coin_500_null_and_http_post_json() -> None:
    calls = {"candles": 0, "transient": 0, "post": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if body.get("type") == "candleSnapshot":
            if body["req"]["coin"] == "RETRYME":
                calls["transient"] += 1
                if calls["transient"] == 1:
                    return httpx.Response(500, json={"error": "temporary"})
                return httpx.Response(
                    200,
                    json=[
                        {
                            "t": int(body["req"]["startTime"]),
                            "o": "1",
                            "h": "2",
                            "l": "1",
                            "c": "1.5",
                            "v": "10",
                        }
                    ],
                )
            calls["candles"] += 1
            return httpx.Response(500, text="null")
        calls["post"] += 1
        if calls["post"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"ok": True})

    http = mock_http(handler)
    assert http.post_json("https://example.test/info", {"type": "ping"}) == {"ok": True}
    assert calls["post"] == 2

    source = get_source("hyperliquid", http)
    req = DownloadRequest(
        "hyperliquid", "perp-usdc", ["UNKNOWN"], "1d", NOW - timedelta(days=2), NOW
    )
    with pytest.raises(ConfigError, match="unknown or unsupported symbol"):
        source.fetch(source.plan(req)[0], req)
    assert calls["candles"] == 1  # HTTP 500 null is not retried as a rate limit

    retry_req = DownloadRequest(
        "hyperliquid", "perp-usdc", ["RETRYME"], "1d", NOW - timedelta(days=2), NOW
    )
    bars = source.fetch(source.plan(retry_req)[0], retry_req)
    assert len(bars) == 1 and calls["transient"] == 2  # non-null 500 still retries


def test_hyperliquid_1m_download_starts_at_the_retained_candles(settings: Settings) -> None:
    starts: list[tuple[str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["type"] == "candleSnapshot"
        req = body["req"]
        starts.append((req["coin"], int(req["startTime"])))
        open_ms = (int(req["startTime"]) // 60_000 + 1) * 60_000
        row = {"t": open_ms, "o": "1", "h": "2", "l": "1", "c": "1.5", "v": "10"}
        return httpx.Response(200, json=[row])

    logs: list[str] = []
    downloads.run_download(  # no start: the default is a year back
        settings,
        {
            "source": "hyperliquid",
            "market": "perp-usdc",
            "symbols": ["BTC", "ETH"],
            "interval": "1m",
            "dataset_id": "hl_1m",
        },
        log=logs.append,
        http=mock_http(handler),
    )
    assert [coin for coin, _ in starts] == ["BTC", "ETH"]
    oldest = datetime.now(UTC) - timedelta(minutes=5001)
    assert all(start >= oldest.timestamp() * 1000 for _, start in starts)
    assert any("starting there" in message for message in logs)


def test_symbol_normalization_and_run_download_preserves_hyperliquid_k_case(
    settings: Settings,
) -> None:
    hl_coins_seen: list[str] = []

    def hl_case_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if body["type"] == "meta":
            return httpx.Response(
                200,
                json={"universe": [{"name": "BTC"}, {"name": "kPEPE"}, {"name": "kSHIB"}]},
            )
        if body["type"] == "candleSnapshot":
            coin = body["req"]["coin"]
            hl_coins_seen.append(coin)
            if coin != "kPEPE":
                return httpx.Response(500, text="null")
            t0 = int(body["req"]["startTime"])
            return httpx.Response(
                200,
                json=[
                    {
                        "t": t0,
                        "T": t0 + 86399999,
                        "o": "0.01",
                        "h": "0.02",
                        "l": "0.01",
                        "c": "0.015",
                        "v": "5000",
                    }
                ],
            )
        if body["type"] == "metaAndAssetCtxs":
            return httpx.Response(
                200,
                json=[
                    {"universe": [{"name": "kPEPE"}]},
                    [{"midPx": "0.015", "prevDayPx": "0.010", "dayNtlVlm": "100000"}],
                ],
            )
        return httpx.Response(404)

    hl_src = get_source("hyperliquid", mock_http(hl_case_handler))
    assert hl_src.normalize_symbol("kPEPE") == "kPEPE"
    assert hl_src.normalize_symbol("btc") == "BTC"
    assert hl_src.normalize_symbol("Btc") == "BTC"
    hl_src.symbols(hl_src.market("perp-usdc"))
    assert hl_src.normalize_symbol("kpepe") == "kPEPE"

    hl_res = downloads.run_download(
        settings,
        {
            "source": "hyperliquid",
            "market": "perp-usdc",
            "symbols": ["kPEPE"],
            "interval": "1d",
            "start": (NOW - timedelta(days=4)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "hl_kpepe",
        },
        http=mock_http(hl_case_handler),
    )
    assert hl_res["symbols"] == ["kPEPE"]
    assert hl_coins_seen == ["kPEPE"]
    hl_frame = pl.read_parquet(settings.data_dir / "hl_kpepe.parquet")
    assert hl_frame["symbol"].unique().to_list() == ["kPEPE"]
    hl_quotes = downloads.quotes(settings, "hl_kpepe", http=mock_http(hl_case_handler))
    assert hl_quotes[0]["symbol"] == "kPEPE" and hl_quotes[0]["price"] == 0.015


def test_the_source_ranks_nothing() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    source = HyperliquidSource(mock_http(handler))
    for market in source.markets:
        assert source.rank(market, mock_http(handler)) == []
    assert requests == []


def test_the_source_writes_the_dataset_format() -> None:
    """``check_source`` runs ``load`` over a mocked vendor and checks the frame (Spec 41 section 6):
    the columns and types, sorted, unique, positive prices, ``low <= open, close <= high``."""
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    millis = [int((midnight - timedelta(days=n)).timestamp()) * 1000 for n in (3, 2, 1)]

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [
            {"t": ms, "T": ms + 86_399_999, "o": "1", "h": "2", "l": "0.5", "c": "1.5", "v": "10"}
            for ms in millis
        ]
        return httpx.Response(200, json=rows)

    request = DownloadRequest(
        HyperliquidSource.id, "perp-usdc", ["BTC"], "1d", midnight - timedelta(days=5), midnight
    )
    check_source(HyperliquidSource, http=mock_http(handler), request=request)
