"""Saved vendor answers give the saved bars, symbols and rankings (``fixtures/saved.json``).

The answers are small and made up. The results beside them are what the class of the core made of
those answers at the ``core_commit`` of the file, so the comparison needs no class of the core. Only
the exact requests of the file are answered, and no test opens a socket.
"""

from __future__ import annotations

import json
import socket
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.testing import check_source
from vector_trading.services import downloads, ohlcv
from vector_trading.services.settings import load_settings
from vector_trading.services.sources import SOURCES, Http
from vector_trading.services.sources.base import Bar, Chunk, DownloadRequest

from vth.community_equitysi import dnse_market_data
from vth.community_equitysi.dnse_market_data import DnseSource, bar_end

HERE = Path(__file__).resolve().parent
SAVED = json.loads((HERE / "fixtures" / "saved.json").read_text(encoding="utf-8"))
MANIFEST = tomllib.loads((HERE.parent / "pyproject.toml").read_text(encoding="utf-8"))
HOSTS = ["api.dnse.com.vn", "datafeed-krx.dnse.com.vn"]


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a test opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(DnseSource, "_cache", {})


def vendor(request: httpx.Request) -> httpx.Response:
    for answer in SAVED["answers"]:
        if (request.method, str(request.url)) == ("GET", answer["url"]):
            return httpx.Response(200, json=answer["json"])
    raise AssertionError(f"no saved answer for {request.method} {request.url}")


def http() -> Http:
    return Http(httpx.MockTransport(vendor), retries=0, sleep=lambda _seconds: None)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def fetched(case: dict[str, Any]) -> list[Bar]:
    start, end = at(case["start"]), at(case["end"])
    request = DownloadRequest(
        DnseSource.id, case["market"], [case["symbol"]], case["interval"], start, end
    )
    return DnseSource(http()).fetch(Chunk(case["symbol"], start, end), request)


def case_id(case: dict[str, Any]) -> str:
    return "-".join(str(case[k]) for k in ("market", "symbol", "interval", "group", "query")
                    if case.get(k))  # fmt: skip


@pytest.mark.parametrize("case", SAVED["bars"], ids=case_id)
def test_a_saved_answer_gives_the_saved_bars(case: dict[str, Any]) -> None:
    assert fetched(case) == [Bar(at(end), *numbers) for end, *numbers in case["bars"]]


@pytest.mark.parametrize("case", SAVED["symbols"], ids=case_id)
def test_a_saved_answer_gives_the_saved_symbols(case: dict[str, Any]) -> None:
    source = DnseSource(http())
    found = source.symbols(source.market(case["market"]), case["group"], case["query"])
    assert [info.to_dict() for info in found] == case["symbols"]


@pytest.mark.parametrize("case", SAVED["rankings"], ids=case_id)
def test_a_saved_answer_gives_the_saved_ranking(case: dict[str, Any]) -> None:
    source = DnseSource()
    found = source.rank(source.market(case["market"]), http())
    assert [[r.symbol, r.name, r.value_per_day] for r in found] == case["ranked"]


@pytest.mark.parametrize(
    ("market", "symbol", "ends"), [("hose", "FPT", "07:45"), ("upcom", "BSR", "08:00")]
)
def test_the_daily_bar_of_the_saved_minutes_ends_at_the_close_of_the_market(
    market: str, symbol: str, ends: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """14:45 in Vietnam for HOSE and 15:00 for UPCOM, in UTC: the daily bars the vendor serves and
    the ones vth makes from the saved 1m answer. The minutes of the first day stop before the close,
    and vth leaves out the last day, which is not over at its last minute."""
    cases = {c["interval"]: c for c in SAVED["bars"] if c["symbol"] == symbol}
    assert {f"{bar.end:%H:%M}" for bar in fetched(cases["1d"])} == {ends}

    monkeypatch.setitem(SOURCES, DnseSource.id, DnseSource)
    monkeypatch.setattr(dnse_market_data, "STOCK_MINUTE_DEPTH_DAYS", 36_500)  # the days are fixed
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    minutes = cases["1m"]
    downloads.run_download(
        settings,
        {"source": "dnse", "market": market, "symbols": [symbol], "interval": "1m",
         "start": minutes["start"], "end": minutes["end"], "dataset_id": "minutes"},
        http=http(),
    )  # fmt: skip
    daily, _ = ohlcv.panel_frame(settings, {"instruments": [symbol], "interval": "1d"})
    first_day = [end for end, *_ in minutes["bars"] if end.startswith("2026-11-16")]
    assert f"{at(first_day[-1]):%H:%M}" < ends
    assert [f"{end:%Y-%m-%d %H:%M}" for end in daily["datetime"]] == [f"2026-11-16 {ends}"]


def test_a_daily_bar_is_dated_at_its_day_in_vietnam() -> None:
    for hour in (0, 2):  # the vendor stamps older days at 00:00 UTC and recent ones at 02:00
        start = datetime(2026, 11, 16, hour, tzinfo=UTC)
        assert bar_end("1d", start) == datetime(2026, 11, 16, 7, 45, tzinfo=UTC)
        assert bar_end("1d", start, "15:00") == datetime(2026, 11, 16, 8, 0, tzinfo=UTC)


def test_minute_history_of_stocks_is_clamped_and_other_sizes_are_refused() -> None:
    """400 days of minutes: a stock starts where the vendor's minutes start, a future is not cut."""
    source = DnseSource(http())
    now = datetime.now(UTC)
    start = now - timedelta(days=400)
    stock = DownloadRequest("dnse", "hose", ["FPT"], "1m", start, now)
    chunks = source.plan(stock)
    depth = timedelta(days=dnse_market_data.STOCK_MINUTE_DEPTH_DAYS)
    assert depth == timedelta(days=95)
    assert timedelta(0) <= chunks[0].start - (now - depth) < timedelta(minutes=1)
    assert stock.extra["clamped_start"] == chunks[0].start.isoformat()
    futures = DownloadRequest("dnse", "futures", ["VN30F1M"], "1m", start, now)
    assert source.plan(futures)[0].start == start  # futures keep years of minutes
    assert "clamped_start" not in futures.extra
    with pytest.raises(ConfigError, match="does not serve interval '60m'"):
        source.plan(DownloadRequest("dnse", "hose", ["FPT"], "60m", start, now))


def test_400_days_of_futures_minutes_are_asked_in_parts_of_180_days_without_a_gap() -> None:
    asked: list[tuple[int, int]] = []

    def empty(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/chart-api/v2/ohlcs/derivative"
        asked.append((int(request.url.params["from"]), int(request.url.params["to"])))
        return httpx.Response(200, json={"t": None})

    source = DnseSource(Http(httpx.MockTransport(empty), retries=0, sleep=lambda _seconds: None))
    end = datetime(2026, 11, 20, tzinfo=UTC)
    start = end - timedelta(days=400)
    request = DownloadRequest("dnse", "futures", ["VN30F1M"], "1m", start, end)
    for chunk in source.plan(request):
        assert source.fetch(chunk, request) == []
    assert [(to - since) / 86_400 for since, to in asked] == [180, 180, 40]
    assert [since for since, _ in asked[1:]] == [to for _, to in asked[:-1]]  # no gap
    assert (asked[0][0], asked[-1][1]) == (int(start.timestamp()), int(end.timestamp()))


def test_a_host_outside_the_manifest_is_refused() -> None:
    assert MANIFEST["tool"]["vth"]["hosts"] == list(DnseSource.hosts) == HOSTS
    source = DnseSource(http())
    assert source.http.hosts == frozenset(HOSTS)
    with pytest.raises(DataError, match=r"asked for elsewhere\.example, a host it does not name"):
        source.http.get_json("https://elsewhere.example/symbols")


def test_the_manifest_asks_for_no_login_and_names_the_price_board_it_never_contacts() -> None:
    manifest = MANIFEST["tool"]["vth"]
    assert manifest["credentials"] == []
    assert manifest["origins"] == [dnse_market_data.ORIGIN]
    assert MANIFEST["project"]["entry-points"] == {
        "vector_trading.sources": {"dnse": "vth.community_equitysi.dnse_market_data:DnseSource"}
    }


def test_the_source_meets_the_contract() -> None:
    check_source(DnseSource)
