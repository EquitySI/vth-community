"""The DEX pool source (GeckoTerminal) against mocked transports (no network)."""

from __future__ import annotations

import runpy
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
from vector_trading.services.sources.base import Chunk, DownloadRequest

from vth_data_dex import DexSource

# The pool addresses live under tests/fixtures/, the one place the secret check lets a long
# public value through. Read by path so the suite runs from its folder and from the root.
_POOLS = runpy.run_path(str(Path(__file__).parent / "fixtures" / "dex_pools.py"))
SOL_POOL: str = _POOLS["SOL_POOL"]
SOL_USDC_POOL: str = _POOLS["SOL_USDC_POOL"]

register_source(DexSource)

NOW = datetime.now(UTC)


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def dex_handler(calls: list[str] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if calls is not None:
            calls.append(f"{path}?{request.url.query.decode()}")
        if path == "/api/v2/networks/trending_pools":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "eth_0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
                            "type": "pool",
                            "attributes": {
                                "address": "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
                                "name": "WETH / USDC 0.05%",
                            },
                            "relationships": {
                                "network": {"data": {"id": "eth", "type": "network"}},
                                "dex": {"data": {"id": "uniswap_v3", "type": "dex"}},
                            },
                        }
                    ],
                    "included": [
                        {
                            "id": "uniswap_v3",
                            "type": "dex",
                            "attributes": {"name": "Uniswap V3 (Ethereum)"},
                        }
                    ],
                },
            )
        if path == "/api/v2/networks/solana/trending_pools":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": f"solana_{SOL_USDC_POOL}",
                            "type": "pool",
                            "attributes": {
                                "address": SOL_USDC_POOL,
                                "name": "SOL / USDC",
                            },
                            "relationships": {
                                "network": {"data": {"id": "solana", "type": "network"}},
                                "dex": {"data": {"id": "raydium", "type": "dex"}},
                            },
                        }
                    ]
                },
            )
        if path == "/api/v2/search/pools":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "polygon_pos_0xabc123",
                            "type": "pool",
                            "attributes": {
                                "address": "0xabc123",
                                "name": "WMATIC / USDC",
                            },
                            "relationships": {
                                "dex": {"data": {"id": "quickswap_v3", "type": "dex"}}
                            },
                        }
                    ],
                    "included": [
                        {
                            "id": "quickswap_v3",
                            "type": "dex",
                            "attributes": {"name": "QuickSwap V3"},
                        }
                    ],
                },
            )
        if path.startswith("/api/v2/networks/eth/pools/") and "/ohlcv/" in path:
            is_day = path.endswith("/day")
            step = 86400 if is_day else 60
            before = int(request.url.params["before_timestamp"])
            t0 = (before // step - 3) * step
            rows = [
                [t0 + i * step, 3000.0 + i, 3050.0, 2980.0, 3020.0 + i, 50000.0]
                for i in range(4)
                if t0 + i * step < before
            ]
            return httpx.Response(
                200,
                json={"data": {"attributes": {"ohlcv_list": list(reversed(rows))}}},
            )
        if path == "/api/v2/networks/eth/pools/0x88e6":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "eth_0x88e6",
                        "attributes": {
                            "address": "0x88e6",
                            "base_token_price_usd": "3125.5",
                            "price_change_percentage": {"h24": "3.4"},
                            "volume_usd": {"h24": "45000000"},
                        },
                    }
                },
            )
        if path == "/api/v2/networks/solana/pools/multi/poolA,poolB":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "attributes": {
                                "address": "poolA",
                                "base_token_price_usd": "180.0",
                                "price_change_percentage": {"h24": "-1.2"},
                                "volume_usd": {"h24": "1200000"},
                            }
                        },
                        {
                            "attributes": {
                                "address": "poolB",
                                "base_token_price_usd": "2.5",
                                "price_change_percentage": {"h24": "5.0"},
                                "h24_volume_usd": "900000",
                            }
                        },
                    ]
                },
            )
        return httpx.Response(404)

    return handler


def test_dex_symbols_search_ohlcv_and_quotes() -> None:
    calls: list[str] = []
    source = get_source("dex", mock_http(dex_handler(calls)))
    market = source.market("pools")
    assert "eth" in [g.id for g in source.groups(market)]

    trending = source.symbols(market)
    assert len(trending) == 1
    assert trending[0].symbol == "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
    assert "WETH / USDC 0.05%" in trending[0].name
    assert "Uniswap V3" in trending[0].name
    assert "Uniswap V3" in trending[0].exchange

    found = source.symbols(market, query="wmatic")
    assert found[0].symbol == "polygon_pos:0xabc123"
    assert found[0].exchange == "QuickSwap V3"

    sol_trending = source.symbols(market, group="solana")
    assert sol_trending[0].symbol == f"solana:{SOL_USDC_POOL}"
    assert sol_trending[0].exchange == "raydium"

    # Invalid pool symbol fails clearly in plan()
    bad_req = DownloadRequest("dex", "pools", ["0x88e6"], "1d", NOW - timedelta(days=5), NOW)
    with pytest.raises(ConfigError, match="<network>:<pool_address>"):
        source.plan(bad_req)

    # Recent 1m bars (within 180-day limit) and forming-bar exclusion on 1d
    pool_sym = "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
    recent_end = NOW.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    req_1m = DownloadRequest(
        "dex",
        "pools",
        [pool_sym],
        "1m",
        recent_end - timedelta(hours=1),
        recent_end,
    )
    bars_1m = source.fetch(source.plan(req_1m)[0], req_1m)
    assert [b.end for b in bars_1m] == sorted(b.end for b in bars_1m)
    assert bars_1m[-1].end == recent_end
    assert any("/ohlcv/minute?" in c for c in calls)

    req_1d = DownloadRequest(
        "dex", "pools", [pool_sym], "1d", NOW - timedelta(days=3), NOW + timedelta(days=2)
    )
    bars_1d = source.fetch(source.plan(req_1d)[0], req_1d)
    assert all(b.end <= datetime.now(UTC) + timedelta(seconds=1) for b in bars_1d)
    assert any("/ohlcv/day?" in c for c in calls)

    q_single = source.quotes(market, ["eth:0x88e6"])
    assert len(q_single) == 1 and q_single[0].price == 3125.5 and q_single[0].change_pct == 3.4

    q_multi = source.quotes(market, ["solana:poolA", "solana:poolB"])
    assert {q.symbol: q.price for q in q_multi} == {"solana:poolA": 180.0, "solana:poolB": 2.5}


def test_dex_minute_aligned_full_1000_bar_windows_preserve_all_bars(settings: Settings) -> None:
    def gecko_1m(request: httpx.Request) -> httpx.Response:
        before = int(request.url.params["before_timestamp"])
        limit = int(request.url.params["limit"])
        newest = before // 60 * 60
        return httpx.Response(
            200,
            json={
                "data": {
                    "attributes": {
                        "ohlcv_list": [[newest - k * 60, 1, 2, 0.5, 1.5, 10] for k in range(limit)]
                    }
                }
            },
        )

    end = NOW.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    start = end - timedelta(minutes=3000)  # 3 full minute-aligned 1000-bar windows
    downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1m",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "dataset_id": "dex_3000",
        },
        http=mock_http(gecko_1m),
    )
    got = set(pl.read_parquet(settings.data_dir / "dex_3000.parquet")["datetime"].to_list())
    want = {start + timedelta(minutes=i + 1) for i in range(3000)}
    assert got == want


def test_dex_clamps_365_day_requests_to_180_days(settings: Settings) -> None:
    floor_limit = int((NOW - timedelta(days=181)).timestamp())

    def dex_180d_handler(request: httpx.Request) -> httpx.Response:
        before_s = int(request.url.params["before_timestamp"])
        if before_s < floor_limit:
            return httpx.Response(
                401,
                json={"error": "You can only access data from the past 180 days with Public API."},
            )
        step = 60 if "/ohlcv/minute" in request.url.path else 86400
        open_s = (before_s // step - 1) * step
        return httpx.Response(
            200,
            json={"data": {"attributes": {"ohlcv_list": [[open_s, 10.0, 11.0, 9.0, 10.5, 50.0]]}}},
        )

    logs: list[str] = []
    source = get_source("dex", mock_http(dex_180d_handler))
    req_1m = DownloadRequest("dex", "pools", ["eth:0xabc"], "1m", NOW - timedelta(days=365), NOW)
    chunks = source.plan(req_1m)
    assert "clamped_start" in req_1m.extra
    assert chunks[0].start >= NOW - timedelta(days=181)

    res = downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1d",
            "start": (NOW - timedelta(days=365)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "dex_365d",
        },
        log=logs.append,
        http=mock_http(dex_180d_handler),
    )
    assert res["rows"] >= 1
    assert any("starting there" in msg for msg in logs)


def test_dex_quotes_batches_over_30_pools_per_network() -> None:
    batches_seen: list[int] = []

    def batch_handler(request: httpx.Request) -> httpx.Response:
        prefix = "/api/v2/networks/eth/pools/multi/"
        assert request.url.path.startswith(prefix)
        addrs = request.url.path[len(prefix) :].split(",")
        batches_seen.append(len(addrs))
        if len(addrs) > 30:
            return httpx.Response(400, json={"errors": [{"title": "maximum 30 addresses allowed"}]})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "attributes": {
                            "address": addr,
                            "base_token_price_usd": "1.25",
                            "price_change_percentage": {"h24": "0.5"},
                            "volume_usd": {"h24": "1000"},
                        }
                    }
                    for addr in addrs
                ]
            },
        )

    source = get_source("dex", mock_http(batch_handler))
    pools = [f"eth:0x{i:040x}" for i in range(35)]
    quotes = source.quotes(source.market("pools"), pools)
    assert batches_seen == [30, 5]
    assert len(quotes) == 35


def test_dex_download_spaces_requests_and_waits_out_the_vendor_rate_limit(
    settings: Settings,
) -> None:
    """``run_download`` gets a client with no delay of its own: the DEX source must ask for one."""
    slept: list[float] = []
    served = 0
    limited_at: float | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal served, limited_at
        if served == 3:  # the window is full until about a minute of waiting has passed
            if limited_at is None:
                limited_at = sum(slept)
            if sum(slept) - limited_at < 55.0:
                return httpx.Response(429, headers={"Retry-After": "0"})
            served = 0
        served += 1
        newest = int(request.url.params["before_timestamp"]) // 60 * 60
        return httpx.Response(
            200,
            json={"data": {"attributes": {"ohlcv_list": [[newest, 1, 2, 0.5, 1.5, 10]]}}},
        )

    end = NOW.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    result = downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1m",
            "start": (end - timedelta(minutes=6000)).isoformat(),
            "end": end.isoformat(),
            "dataset_id": "dex_limited",
        },
        http=Http(httpx.MockTransport(handler), sleep=slept.append),
    )
    assert result["rows"] == 6
    assert len([s for s in slept if 1.5 < s <= 2.1]) >= 5  # every request after the first


def test_dex_volume_is_the_base_token_amount() -> None:
    open_s = int(datetime(2024, 1, 1, tzinfo=UTC).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [[open_s, 1400.0, 1600.0, 1300.0, 1500.0, 3000.0]]  # volume in USD
        return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": rows}}})

    source = get_source("dex", mock_http(handler))
    request = DownloadRequest(
        "dex",
        "pools",
        ["eth:0xabc"],
        "1d",
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 2, tzinfo=UTC),
    )
    [bar] = source.fetch(Chunk("eth:0xabc", request.start, request.end), request)
    assert bar.volume == pytest.approx(2.0)  # 3000 USD at a close of 1500 USD
    assert any("volume" in note.lower() for note in source.notes)


@pytest.mark.parametrize(
    "symbol",
    [
        "eth:a/../..",
        "eth:..",
        "eth:.",
        "eth:0xabc?x=1",
        "eth:0xabc#frag",
        "eth:aaa,bbb",
        "eth:%2e%2e",
        "eth:0x abc",
        "../../tokens:abc",
        "eth/pools:abc",
    ],
)
def test_dex_refuses_an_id_that_would_rewrite_the_url(symbol: str) -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        return httpx.Response(200, json={"data": []})

    source = get_source("dex", mock_http(handler))
    request = DownloadRequest("dex", "pools", [symbol], "1d", NOW - timedelta(days=3), NOW)
    with pytest.raises(ConfigError):
        source.plan(request)
    with pytest.raises(ConfigError):
        source.fetch(Chunk(symbol, request.start, request.end), request)
    with pytest.raises(ConfigError):
        source.quotes(source.market("pools"), [symbol])
    assert sent == []


def test_dex_refuses_a_group_that_would_rewrite_the_url_and_keeps_real_ids() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"data": []})

    source = get_source("dex", mock_http(handler))
    market = source.market("pools")
    for query in (None, "weth"):
        with pytest.raises(ConfigError):
            source.symbols(market, group="../../search/pools?query=zz#", query=query)
    assert paths == []

    source.symbols(market, group="sui-network")
    assert paths == ["/api/v2/networks/sui-network/trending_pools"]
    for symbol in (
        "ton:EQAJ_seDWXCvKh7zObjzByO4quyDzAcaZjRgsmTnyMumXR1H-",
        "sui-network:0xabc::pool_v3.Pool",
        "polygon_pos:0xabc123",
    ):
        paths.clear()
        source.quotes(market, [symbol])
        network, pool = symbol.split(":", 1)
        assert paths == [f"/api/v2/networks/{network}/pools/{pool}"]


def test_symbol_normalization_and_run_download_preserves_solana_case(
    settings: Settings,
) -> None:
    sol_pool = SOL_POOL
    sol_id = f"solana:{sol_pool}"
    dex_paths: list[str] = []

    def dex_case_handler(request: httpx.Request) -> httpx.Response:
        dex_paths.append(request.url.path)
        if request.url.path == f"/api/v2/networks/solana/pools/{sol_pool}/ohlcv/day":
            start_day = int(
                (NOW - timedelta(days=3))
                .replace(hour=0, minute=0, second=0, microsecond=0)
                .timestamp()
            )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "attributes": {
                            "ohlcv_list": [
                                [start_day + k * 86400, 1.0, 2.0, 0.5, 1.5, 100.0] for k in range(2)
                            ]
                        }
                    }
                },
            )
        if request.url.path == f"/api/v2/networks/solana/pools/{sol_pool}":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "attributes": {
                            "address": sol_pool,
                            "base_token_price_usd": "199.5",
                            "price_change_percentage": {"h24": "2.0"},
                            "volume_usd": {"h24": "1000000"},
                        }
                    }
                },
            )
        return httpx.Response(404)

    dex_src = get_source("dex", mock_http(dex_case_handler))
    assert dex_src.normalize_symbol(f"Solana:{sol_pool}") == sol_id
    assert dex_src.normalize_symbol("ETH:0xAbCdEf") == "eth:0xAbCdEf"

    dex_res = downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": [f"SOLANA:{sol_pool}"],
            "interval": "1d",
            "start": (NOW - timedelta(days=4)).date().isoformat(),
            "end": (NOW - timedelta(days=1)).date().isoformat(),
            "dataset_id": "sol_pool",
        },
        http=mock_http(dex_case_handler),
    )
    assert dex_res["symbols"] == [sol_id]
    assert f"/api/v2/networks/solana/pools/{sol_pool}/ohlcv/day" in dex_paths
    sol_frame = pl.read_parquet(settings.data_dir / "sol_pool.parquet")
    assert sol_frame["symbol"].unique().to_list() == [sol_id]
    sol_quotes = downloads.quotes(settings, "sol_pool", http=mock_http(dex_case_handler))
    assert sol_quotes[0]["symbol"] == sol_id and sol_quotes[0]["price"] == 199.5


def test_dex_clips_out_of_window_bars(settings: Settings) -> None:
    day_s = 86400

    def dex_inclusive(request: httpx.Request) -> httpx.Response:
        before_s = int(request.url.params["before_timestamp"])
        newest = before_s // day_s * day_s
        return httpx.Response(
            200,
            json={
                "data": {
                    "attributes": {
                        "ohlcv_list": [[newest - k * day_s, 1, 2, 0.5, 1.5, 25] for k in range(180)]
                    }
                }
            },
        )

    end_day = (NOW - timedelta(days=5)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_day = end_day - timedelta(days=3)
    downloads.run_download(
        settings,
        {
            "source": "dex",
            "market": "pools",
            "symbols": ["eth:0xabc"],
            "interval": "1d",
            "start": start_day.date().isoformat(),
            "end": end_day.date().isoformat(),
            "dataset_id": "dex_clip",
        },
        http=mock_http(dex_inclusive),
    )
    dex_df = pl.read_parquet(settings.data_dir / "dex_clip.parquet")
    assert dex_df.height == 3
    assert dex_df["datetime"].min() == start_day + timedelta(days=1)
    assert dex_df["datetime"].max() == end_day


def test_the_source_ranks_nothing() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    source = DexSource(mock_http(handler))
    for market in source.markets:
        assert source.rank(market, mock_http(handler)) == []
    assert requests == []


def test_the_source_writes_the_dataset_format() -> None:
    """``check_source`` runs ``load`` over a mocked vendor and checks the frame (Spec 41 section 6):
    the columns and types, sorted, unique, positive prices, ``low <= open, close <= high``."""
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    millis = [int((midnight - timedelta(days=n)).timestamp()) * 1000 for n in (3, 2, 1)]

    def handler(request: httpx.Request) -> httpx.Response:
        rows = [[ms // 1000, 1, 2, 0.5, 1.5, 10] for ms in millis[::-1]]
        return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": rows}}})

    request = DownloadRequest(
        DexSource.id,
        "pools",
        ["eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"],
        "1d",
        midnight - timedelta(days=5),
        midnight,
    )
    check_source(DexSource, http=mock_http(handler), request=request)
