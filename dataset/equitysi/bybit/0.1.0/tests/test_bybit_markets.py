"""The broker markets of bybit (Spec 27 sections 15.1 to 15.3) through core's symbol lists, over a
recorded vendor: no network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from vector_trading.services import markets, symbol_lists
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, Http, register_source

from vth_data_bybit import BybitSource

register_source(BybitSource)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


class Vendor:
    """A recorded vendor: the answer by path, and every request that was made."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers[request.url.path]
        if callable(answer):
            answer = answer(request)
        return httpx.Response(200, json=answer)

    def http(self) -> Http:
        return Http(httpx.MockTransport(self), sleep=lambda seconds: None)

    def calls(self) -> list[str]:
        return [f"{r.url.host}{r.url.path}" for r in self.requests]


def test_the_broker_markets_are_listed_where_the_package_is_installed() -> None:
    assert SOURCES["bybit"] is BybitSource
    ids = [m.id for m in markets.available() if m.broker == "bybit"]
    assert ids == ["bybit_spot", "bybit_perp"]
    spot = markets.get("bybit_spot")
    assert (spot.broker_name, spot.currency, spot.timezone) == (BybitSource.name, "USDT", "UTC")


def test_bybit_ranks_by_turnover(settings: Settings) -> None:
    rows = [
        {"symbol": "AAAUSDT", "status": "Trading", "quoteCoin": "USDT", "baseCoin": "AAA"},
        {"symbol": "BBBUSDT", "status": "Trading", "quoteCoin": "USDT", "baseCoin": "BBB"},
        {"symbol": "OFFUSDT", "status": "Closed", "quoteCoin": "USDT"},
    ]
    tickers = [
        {"symbol": "AAAUSDT", "turnover24h": "10"},
        {"symbol": "BBBUSDT", "turnover24h": "20"},
        {"symbol": "OFFUSDT", "turnover24h": "99"},
    ]
    vendor = Vendor(
        {
            "/v5/market/instruments-info": {"retCode": 0, "result": {"list": rows}},
            "/v5/market/tickers": {"retCode": 0, "result": {"list": tickers}},
        }
    )
    found = symbol_lists.get(settings, "bybit_spot", vendor.http())["symbols"]
    assert [(e["symbol"], e["value_per_day"]) for e in found] == [
        ("BBBUSDT", 20.0),
        ("AAAUSDT", 10.0),
    ]
    assert vendor.calls() == [
        "api.bybit.com/v5/market/instruments-info",
        "api.bybit.com/v5/market/tickers",
    ]
    assert {r.url.params["category"] for r in vendor.requests} == {"spot"}
