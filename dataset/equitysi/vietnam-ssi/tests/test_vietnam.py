"""The Vietnam (SSI iboard) source against mocked endpoints (no network)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
import yaml
from vector_trading.errors import DataError
from vector_trading.extensions.testing import check_source
from vector_trading.services import downloads
from vector_trading.services.profiles import get_profile
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http, get_source, register_source
from vector_trading.services.sources.base import DownloadRequest

from vth_data_vietnam_ssi import VietnamSource

register_source(VietnamSource)

NOW = datetime.now(UTC)
#: The market profiles are plugins of this repository, not files of the core.
PROFILES = Path(__file__).resolve().parents[4] / "profile" / "equitysi"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def install_profile(settings: Settings, market_id: str) -> None:
    """Put the profile in the profiles folder, as `vth plugins install` does."""
    source = PROFILES / market_id.replace("_", "-") / "src" / "profile.yaml"
    setup = yaml.safe_load(source.read_text(encoding="utf-8"))["profile"]
    target = settings.profiles_dir / f"{market_id}.yaml"
    target.write_text(yaml.safe_dump(setup, sort_keys=False), encoding="utf-8")


def mock_http(handler: Any, cancel: Any = None, log: Any = None) -> Http:
    return Http(httpx.MockTransport(handler), cancel=cancel, log=log, sleep=lambda s: None)


def ts(day: str, hour: int = 0) -> int:
    return int(datetime.fromisoformat(f"{day}T{hour:02d}:00:00+00:00").timestamp())


def vietnam_handler(calls: list[httpx.Request] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        url = str(request.url)
        if "charts/history" in url:
            symbol = request.url.params["symbol"]
            if symbol == "NOPE":
                return httpx.Response(
                    200, json={"code": "SUCCESS", "data": {"t": None, "s": "no_data"}}
                )
            res = request.url.params["resolution"]
            start = ts("2024-03-04")
            step = 86400 if res == "1D" else 3600
            n = 3
            base = 20.0 if symbol in ("FPT", "ACB") else 1800.0
            return httpx.Response(
                200,
                json={
                    "code": "SUCCESS",
                    "data": {
                        "t": [start + i * step for i in range(n)],
                        "o": [base + i for i in range(n)],
                        "h": [base + i + 1 for i in range(n)],
                        "l": [base + i - 1 for i in range(n)],
                        "c": [base + i + 0.5 for i in range(n)],
                        "v": [1000 * (i + 1) for i in range(n)],
                    },
                },
            )
        if "/stock/exchange/hose" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "stockSymbol": "FPT",
                            "exchange": "hose",
                            "stockType": "s",
                            "companyNameVi": "FPT Corp",
                        },
                        {
                            "stockSymbol": "CFPT2301",
                            "exchange": "hose",
                            "stockType": "w",
                            "companyNameVi": "CW",
                        },
                        {
                            "stockSymbol": "ACB",
                            "exchange": "hose",
                            "stockType": "s",
                            "companyNameVi": "ACB Bank",
                        },
                    ]
                },
            )
        if "/stock/group/VN30" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "stockSymbol": "ACB",
                            "exchange": "hose",
                            "stockType": "s",
                            "companyNameVi": "ACB",
                        },
                    ]
                },
            )
        if url.endswith("/stock/FPT"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "stockSymbol": "FPT",
                        "matchedPrice": 50100,
                        "priceChangePercent": 1.11,
                        "stockVol": 14372200,
                        "exchangeSession": "LO",
                    }
                },
            )
        if url.endswith("/exchange-index/VNINDEX"):
            return httpx.Response(
                200, json={"data": {"indexValue": 1734.93, "changePercent": 0.01, "allQty": 6.5e8}}
            )
        return httpx.Response(404)

    return handler


def test_vietnam_prices_are_converted_from_thousand_vnd_and_daily_bars_end_at_the_close() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    request = DownloadRequest("vietnam", "hose", ["FPT"], "1d", NOW - timedelta(days=900), NOW)
    bars = source.fetch(source.plan(request)[0], request)
    assert [b.close for b in bars] == [20500.0, 21500.0, 22500.0]
    assert bars[0].end == datetime(2024, 3, 4, 7, 45, tzinfo=UTC), "14:45 Asia/Ho_Chi_Minh"


def test_vietnam_intraday_bar_end_is_start_plus_resolution_and_the_period_is_clamped() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    request = DownloadRequest("vietnam", "hose", ["FPT"], "1m", NOW - timedelta(days=400), NOW)
    chunks = source.plan(request)
    assert "clamped_start" in request.extra
    assert chunks[0].start >= NOW - timedelta(days=32)
    bars = source.fetch(chunks[0], request)
    assert bars[0].end == datetime(2024, 3, 4, 0, 1, tzinfo=UTC)


def test_vietnam_symbol_lists_exclude_warrants_and_support_groups_and_search() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    hose = source.market("hose")
    assert [s.symbol for s in source.symbols(hose)] == ["ACB", "FPT"]
    assert [s.symbol for s in source.symbols(hose, group="VN30")] == ["ACB"]
    assert [s.symbol for s in source.symbols(hose, query="fpt")] == ["FPT"]
    assert "VN30" in [g.id for g in source.groups(hose)]
    futures = source.symbols(source.market("futures"))
    assert {s.symbol for s in futures} >= {"VN30F1M", "VN30F2M"}


def test_vietnam_markets_are_flagged_and_indices_are_not_tradable() -> None:
    markets = {m.id: m for m in get_source("vietnam", mock_http(vietnam_handler())).markets}
    assert all(m.domestic for m in markets.values())
    assert markets["index"].tradable is False and markets["hose"].tradable is True
    assert markets["futures"].default_scale == 100_000.0
    assert markets["hose"].profile == "vn_stock_hose"


def test_vietnam_download_writes_vnd_prices_and_a_provenance_sidecar(settings: Settings) -> None:
    result = downloads.run_download(
        settings,
        {"source": "vietnam", "market": "hose", "symbols": ["fpt", "ACB", "NOPE"], "interval": "1d",
         "start": "2024-01-01", "end": "2024-12-31", "dataset_id": "vn_test"},
        http=mock_http(vietnam_handler()),
    )  # fmt: skip
    assert (
        result["rows"] == 6
        and result["skipped"] == ["NOPE"]
        and result["symbols"] == ["ACB", "FPT"]
    )
    frame = pl.read_parquet(settings.data_dir / "vn_test.parquet")
    assert frame.columns == ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    assert frame.filter(pl.col("symbol") == "FPT")["close"].to_list() == [20500.0, 21500.0, 22500.0]
    meta = downloads.read_meta(settings, "vn_test")
    assert meta["source"] == "vietnam" and meta["market"] == "hose" and meta["skipped"] == ["NOPE"]


def test_futures_are_scaled_by_the_contract_multiplier(settings: Settings) -> None:
    downloads.run_download(
        settings,
        {"source": "vietnam", "market": "futures", "symbols": ["VN30F1M"], "interval": "1d",
         "start": "2024-01-01", "end": "2024-12-31", "dataset_id": "vn30f"},
        http=mock_http(vietnam_handler()),
    )  # fmt: skip
    close = pl.read_parquet(settings.data_dir / "vn30f.parquet")["close"].to_list()
    assert close[0] == pytest.approx(1800.5 * 100_000)
    assert downloads.read_meta(settings, "vn30f")["scale"] == 100_000.0


def test_every_market_with_a_profile_closes_when_its_last_session_ends(settings: Settings) -> None:
    markets = [m for m in VietnamSource.markets if m.profile]
    assert markets
    for market in markets:
        install_profile(settings, market.profile)
        profile = get_profile(settings, market.profile)
        assert market.timezone == profile.timezone, market.id
        assert market.close == profile.trading_sessions[-1].split("-")[1], market.id


def test_a_market_without_a_profile_states_its_close() -> None:
    closes = {m.id: (m.timezone, m.close) for m in VietnamSource.markets if not m.profile}
    assert closes["index"] == ("Asia/Ho_Chi_Minh", "14:45")


def test_vietnam_quotes_are_in_vnd_and_futures_use_the_last_bar() -> None:
    source = get_source("vietnam", mock_http(vietnam_handler()))
    [stock] = source.quotes(source.market("hose"), ["FPT", "NOPE"])
    assert (stock.symbol, stock.price, stock.change_pct, stock.session) == (
        "FPT",
        50100.0,
        1.11,
        "LO",
    )
    [index] = source.quotes(source.market("index"), ["VNINDEX"])
    assert index.price == 1734.93
    [future] = source.quotes(source.market("futures"), ["VN30F1M"])
    assert future.price == pytest.approx(1802.5 * 100_000)


def test_no_data_at_all_is_an_error_with_advice(settings: Settings) -> None:
    with pytest.raises(DataError, match="returned no bars"):
        downloads.run_download(
            settings,
            {"source": "vietnam", "market": "hose", "symbols": ["NOPE"], "interval": "1d",
             "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "x"},
            http=mock_http(vietnam_handler()),
        )  # fmt: skip


def test_a_bar_returned_by_two_adjacent_windows_is_stored_once(settings: Settings) -> None:
    """Found against the real vendor: the Vietnam source returns the boundary day in both windows of a long
    daily request (it showed up as a duplicate (symbol, datetime) in the panel validator)."""
    result = downloads.run_download(
        settings,
        {"source": "vietnam", "market": "hose", "symbols": ["FPT"], "interval": "1d",
         "start": "2016-01-01", "end": "2024-12-31", "dataset_id": "long"},
        http=mock_http(vietnam_handler()),
    )  # fmt: skip
    assert (
        len(
            get_source("vietnam").plan(
                DownloadRequest(
                    "vietnam", "hose", ["FPT"], "1d", datetime(2016, 1, 1, tzinfo=UTC), NOW
                )
            )
        )
        > 1
    )
    assert result["rows"] == 3


def test_the_source_ranks_nothing() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    source = VietnamSource(mock_http(handler))
    for market in source.markets:
        assert source.rank(market, mock_http(handler)) == []
    assert requests == []


def test_the_source_writes_the_dataset_format() -> None:
    """``check_source`` runs ``load`` over a mocked vendor and checks the frame (Spec 41 section 6)."""
    request = DownloadRequest(
        "vietnam",
        "hose",
        ["FPT", "ACB"],
        "1d",
        datetime(2024, 3, 1, tzinfo=UTC),
        datetime(2024, 3, 31, tzinfo=UTC),
    )
    check_source(VietnamSource, http=mock_http(vietnam_handler()), request=request)


@pytest.mark.parametrize(("market", "minute"), [("hose", (7, 45)), ("upcom", (8, 0))])
def test_a_daily_bar_ends_at_its_markets_close(
    settings: Settings, market: str, minute: tuple[int, int]
) -> None:
    downloads.run_download(
        settings,
        {
            "source": "vietnam",
            "market": market,
            "symbols": ["FPT"],
            "interval": "1d",
            "start": "2024-03-01",
            "end": "2024-03-31",
            "dataset_id": "vn",
        },
        http=mock_http(vietnam_handler()),
    )
    ends = pl.read_parquet(settings.data_dir / "vn.parquet")["datetime"].to_list()
    assert ends[:2] == [
        datetime(2024, 3, 4, *minute, tzinfo=UTC),
        datetime(2024, 3, 5, *minute, tzinfo=UTC),
    ]
