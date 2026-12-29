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

from vth.community_equitysi.binance_market_data import BinanceSource

HERE = Path(__file__).resolve().parent
SAVED = json.loads((HERE / "fixtures" / "saved.json").read_text(encoding="utf-8"))
MANIFEST = tomllib.loads((HERE.parent / "pyproject.toml").read_text(encoding="utf-8"))
HOSTS = ["data-api.binance.vision", "fapi.binance.com"]


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a test opened a socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(BinanceSource, "_info", {})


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
        BinanceSource.id, case["market"], [case["symbol"]], case["interval"], start, end
    )
    return BinanceSource(http()).fetch(Chunk(case["symbol"], start, end), request)


def case_id(case: dict[str, Any]) -> str:
    return "-".join(str(case[k]) for k in ("market", "symbol", "interval", "group", "query")
                    if case.get(k))  # fmt: skip


@pytest.mark.parametrize("case", SAVED["bars"], ids=case_id)
def test_a_saved_answer_gives_the_saved_bars(case: dict[str, Any]) -> None:
    assert fetched(case) == [Bar(at(end), *numbers) for end, *numbers in case["bars"]]


@pytest.mark.parametrize("case", SAVED["symbols"], ids=case_id)
def test_a_saved_answer_gives_the_saved_symbols(case: dict[str, Any]) -> None:
    source = BinanceSource(http())
    found = source.symbols(source.market(case["market"]), case["group"], case["query"])
    assert [info.to_dict() for info in found] == case["symbols"]


@pytest.mark.parametrize("case", SAVED["rankings"], ids=case_id)
def test_a_saved_answer_gives_the_saved_ranking(case: dict[str, Any]) -> None:
    source = BinanceSource()
    found = source.rank(source.market(case["market"]), http())
    assert [[r.symbol, r.name, r.value_per_day] for r in found] == case["ranked"]


def test_a_host_outside_the_manifest_is_refused() -> None:
    assert MANIFEST["tool"]["vth"]["hosts"] == list(BinanceSource.hosts) == HOSTS
    source = BinanceSource(http())
    assert source.http.hosts == frozenset(HOSTS)
    with pytest.raises(DataError, match=r"asked for elsewhere\.example, a host it does not name"):
        source.http.get_json("https://elsewhere.example/symbols")


def test_the_manifest_asks_for_no_login() -> None:
    manifest = MANIFEST["tool"]["vth"]
    assert manifest["credentials"] == []
    assert MANIFEST["project"]["entry-points"] == {
        "vector_trading.sources": {
            "binance": "vth.community_equitysi.binance_market_data:BinanceSource"
        }
    }


def test_the_source_meets_the_contract() -> None:
    check_source(BinanceSource)


@pytest.mark.parametrize("case", SAVED["quotes"], ids=case_id)
def test_a_saved_answer_gives_the_saved_quotes(case: dict[str, Any]) -> None:
    source = BinanceSource(http())
    found = source.quotes(source.market(case["market"]), case["asked"])
    assert [[q.symbol, q.price, q.change_pct, q.volume] for q in found] == case["quotes"]


def test_minutes_are_asked_for_in_windows_of_1000_bars() -> None:
    start, end = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 2, tzinfo=UTC)
    request = DownloadRequest("binance", "spot-usdt", ["BTCUSDT"], "1m", start, end)
    windows = [(chunk.start, chunk.end) for chunk in BinanceSource().plan(request)]
    middle = start + timedelta(minutes=1000)
    assert windows == [(start, middle), (middle, end)]


def test_an_unknown_symbol_is_the_vendor_s_own_message() -> None:
    said = {"code": -1121, "msg": "Invalid symbol."}
    client = Http(httpx.MockTransport(lambda _r: httpx.Response(200, json=said)), retries=0)
    start, end = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 2, tzinfo=UTC)
    request = DownloadRequest("binance", "spot-usdt", ["BAD"], "1d", start, end)
    with pytest.raises(ConfigError, match=r"Invalid symbol\. \(symbol BAD\)"):
        BinanceSource(client).fetch(Chunk("BAD", start, end), request)


@pytest.mark.parametrize(("market", "host"), [("spot-usdt", HOSTS[0]), ("perp-usdt", HOSTS[1])])
def test_a_download_names_the_one_host_of_its_market(market: str, host: str) -> None:
    assert BinanceSource().download_hosts(market) == (host,)
