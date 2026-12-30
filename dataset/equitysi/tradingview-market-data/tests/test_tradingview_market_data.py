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
from vector_trading.services.sources import Http
from vector_trading.services.sources.base import Bar, Chunk, DownloadRequest

from vth.community_equitysi.tradingview_market_data import TradingViewSource

HERE = Path(__file__).resolve().parent
SAVED = json.loads((HERE / "fixtures" / "saved.json").read_text(encoding="utf-8"))
MANIFEST = tomllib.loads((HERE.parent / "pyproject.toml").read_text(encoding="utf-8"))
HOSTS = ["scanner.tradingview.com"]


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a test opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def vendor(request: httpx.Request) -> httpx.Response:
    asked = (request.method, str(request.url), json.loads(request.content))
    for answer in SAVED["answers"]:
        if asked == (answer["method"], answer["url"], answer["body"]):
            return httpx.Response(200, json=answer["json"])
    raise AssertionError(f"no saved answer for {request.method} {request.content!r}")


def http() -> Http:
    return Http(httpx.MockTransport(vendor), retries=0, sleep=lambda _seconds: None)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def fetched(case: dict[str, Any]) -> list[Bar]:
    start, end = at(case["start"]), at(case["end"])
    request = DownloadRequest(
        TradingViewSource.id, case["market"], [case["symbol"]], case["interval"], start, end
    )
    return TradingViewSource(http()).fetch(Chunk(case["symbol"], start, end), request)


def case_id(case: dict[str, Any]) -> str:
    return "-".join(str(case[k]) for k in ("market", "symbol", "interval", "group", "query")
                    if case.get(k))  # fmt: skip


@pytest.mark.parametrize("case", SAVED["bars"], ids=case_id)
def test_a_saved_answer_gives_the_saved_bars(case: dict[str, Any]) -> None:
    assert fetched(case) == [Bar(at(end), *numbers) for end, *numbers in case["bars"]]


@pytest.mark.parametrize("case", SAVED["symbols"], ids=case_id)
def test_a_saved_answer_gives_the_saved_symbols(case: dict[str, Any]) -> None:
    source = TradingViewSource(http())
    found = source.symbols(source.market(case["market"]), case["group"], case["query"])
    assert [info.to_dict() for info in found] == case["symbols"]


@pytest.mark.parametrize("case", SAVED["rankings"], ids=case_id)
def test_a_saved_answer_gives_the_saved_ranking(case: dict[str, Any]) -> None:
    source = TradingViewSource()
    found = source.rank(source.market(case["market"]), http())
    assert [[r.symbol, r.name, r.value_per_day] for r in found] == case["ranked"]


def test_a_host_outside_the_manifest_is_refused() -> None:
    assert MANIFEST["tool"]["vth"]["hosts"] == list(TradingViewSource.hosts) == HOSTS
    source = TradingViewSource(http())
    assert source.http.hosts == frozenset(HOSTS)
    with pytest.raises(DataError, match=r"asked for elsewhere\.example, a host it does not name"):
        source.http.get_json("https://elsewhere.example/global/scan")


def test_the_manifest_asks_for_no_login() -> None:
    manifest = MANIFEST["tool"]["vth"]
    assert manifest["credentials"] == []
    assert MANIFEST["project"]["entry-points"] == {
        "vector_trading.sources": {
            "tradingview": "vth.community_equitysi.tradingview_market_data:TradingViewSource"
        }
    }


def test_the_source_meets_the_contract() -> None:
    check_source(TradingViewSource)


def request_of(symbol: str, interval: str = "1d") -> DownloadRequest:
    start, end = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 20, tzinfo=UTC)
    return DownloadRequest("tradingview", "global", [symbol], interval, start, end)


@pytest.mark.parametrize("symbol", ["AAPL", "NASDAQ:", ":AAPL", "NASDAQ:AAPL/x", "A:B,C"])
def test_a_symbol_that_is_not_exchange_ticker_is_refused_before_any_request(symbol: str) -> None:
    with pytest.raises(ConfigError, match="EXCHANGE:TICKER"):
        TradingViewSource(http()).plan(request_of(symbol))


@pytest.mark.parametrize("answer", [[], {"data": None}, {"totalCount": 0}, "<html>"])
def test_an_answer_that_is_not_a_scan_is_a_data_error(answer: Any) -> None:
    client = Http(httpx.MockTransport(lambda _r: httpx.Response(200, json=answer)), retries=0)
    request = request_of("NASDAQ:DEMO")
    with pytest.raises(DataError, match="not a scan result"):
        TradingViewSource(client).fetch(Chunk("NASDAQ:DEMO", request.start, request.end), request)


def test_a_404_says_that_the_unofficial_address_may_have_changed() -> None:
    client = Http(httpx.MockTransport(lambda _r: httpx.Response(404)), retries=0)
    request = request_of("NASDAQ:DEMO")
    with pytest.raises(DataError, match="may have changed"):
        TradingViewSource(client).fetch(Chunk("NASDAQ:DEMO", request.start, request.end), request)
    assert "Unofficial public endpoint" in TradingViewSource.notes[0]


#: Three made-up days of NASDAQ:DEMO as the scanner sends them, and its latest 60 minute bar, which
#: opened on 2026-11-17 at 20:30 UTC.
DAILY = SAVED["answers"][0]["json"]["data"][0]["d"]
HOUR = [103.2, 103.9, 103.0, 103.5, 90, 1794947400, "America/New_York"]


def scanner(row: list[Any], ticker: str = "NASDAQ:DEMO") -> TradingViewSource:
    """A source whose scanner knows ``ticker`` only, with ``row`` as its columns."""

    def answer(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["symbols"] == {"tickers": [ticker]}
        return httpx.Response(200, json={"totalCount": 1, "data": [{"s": ticker, "d": row}]})

    return TradingViewSource(Http(httpx.MockTransport(answer), retries=0))


def test_a_bar_that_ends_after_the_request_is_cut() -> None:
    request = request_of("NASDAQ:DEMO", "60m")
    request.end = datetime(2026, 11, 17, 21, 30, tzinfo=UTC)
    assert scanner(HOUR).load(request)["datetime"].to_list() == [request.end]
    request.end -= timedelta(minutes=30)
    assert scanner(HOUR).load(request).is_empty()


def test_the_bar_of_today_is_still_forming_and_is_not_loaded() -> None:
    opened = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    row = [10.0, 11.0, 9.0, 10.5, 100, int(opened.timestamp()), *[None] * 12, "Etc/UTC"]
    request = request_of("BINANCE:DEMOUSDT")
    request.start, request.end = opened - timedelta(days=3), opened + timedelta(days=3)
    source = scanner(row, "BINANCE:DEMOUSDT")
    assert source.fetch(source.plan(request)[0], request)  # the scanner does send it
    assert source.load(request).is_empty()


def test_an_unknown_timezone_reads_the_day_in_utc() -> None:
    """A bar that opens from 16:00 on belongs to the next day. The hour is the one in UTC when the
    zone is unknown or missing: 15:00 UTC is before 16:00 there, and after it in Vietnam."""
    evening = int(datetime(2026, 11, 16, 22, tzinfo=UTC).timestamp())
    afternoon = int(datetime(2026, 11, 16, 15, tzinfo=UTC).timestamp())
    for opened, zone, ends in (
        (evening, "Mars/Olympus", 18),
        (afternoon, "Mars/Olympus", 17),
        (afternoon, None, 17),
        (afternoon, "Asia/Ho_Chi_Minh", 18),
    ):
        row = [103, 104, 102.5, 103.5, 700, opened, *[None] * 12, zone]
        frame = scanner(row).load(request_of("NASDAQ:DEMO"))
        assert frame["datetime"].to_list() == [datetime(2026, 11, ends, tzinfo=UTC)], (opened, zone)


def test_a_short_answer_is_padded_with_nulls() -> None:
    assert scanner(DAILY).load(request_of("NASDAQ:DEMO"))["close"].to_list() == [102, 103, 103.5]
    assert scanner(DAILY[:6]).load(request_of("NASDAQ:DEMO"))["close"].to_list() == [103.5]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_an_http_error_is_a_data_error_naming_the_host(status: int) -> None:
    client = Http(httpx.MockTransport(lambda _r: httpx.Response(status)), retries=0)
    with pytest.raises(DataError, match=r"scanner\.tradingview\.com"):
        TradingViewSource(client).load(request_of("NASDAQ:DEMO"))


@pytest.mark.parametrize(
    "symbol", ["BINANCE:BTCUSDT", "CME_MINI:ES1!", "NYSE:BRK.B", "TVC:US10Y", "HOSE:VNM"]
)
def test_the_usual_symbols_are_accepted(symbol: str) -> None:
    [chunk] = TradingViewSource(http()).plan(request_of(symbol))
    assert chunk.symbol == symbol


@pytest.mark.parametrize("interval", ["1w", "1M", "3m", "1h"])
def test_an_interval_the_scanner_cannot_serve_is_refused(interval: str) -> None:
    with pytest.raises(ConfigError, match="does not serve interval"):
        TradingViewSource(http()).plan(request_of("NASDAQ:DEMO", interval))


def test_symbols_are_upper_cased() -> None:
    assert TradingViewSource(http()).normalize_symbol(" nasdaq:demo ") == "NASDAQ:DEMO"
