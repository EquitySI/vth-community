"""The broker markets of okx (Spec 27 sections 15.1 to 15.3) through core's symbol lists, over a
recorded vendor: no network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from vector_trading.services import markets, symbol_lists
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, Http, register_source

from vth_data_okx import OkxSource

register_source(OkxSource)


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
    assert SOURCES["okx"] is OkxSource
    ids = [m.id for m in markets.available() if m.broker == "okx"]
    assert ids == ["okx_spot", "okx_perp"]
    spot = markets.get("okx_spot")
    assert (spot.broker_name, spot.currency, spot.timezone) == (OkxSource.name, "USDT", "UTC")


def test_an_okx_swap_ranks_by_base_volume_times_last_price(settings: Settings) -> None:
    rows = [
        {"instId": f"{base}-USDT-SWAP", "state": "live", "settleCcy": "USDT", "ctValCcy": base}
        for base in ("DEAR", "CHEAP", "NOPRICE")
    ]
    tickers = [
        {"instId": "DEAR-USDT-SWAP", "volCcy24h": "2", "last": "1000"},
        {"instId": "CHEAP-USDT-SWAP", "volCcy24h": "500", "last": "2"},
        {"instId": "NOPRICE-USDT-SWAP", "volCcy24h": "900"},
    ]
    vendor = Vendor(
        {
            "/api/v5/public/instruments": {"code": "0", "data": rows},
            "/api/v5/market/tickers": {"code": "0", "data": tickers},
        }
    )
    found = symbol_lists.get(settings, "okx_perp", vendor.http())["symbols"]
    assert [(e["symbol"], e["value_per_day"]) for e in found] == [
        ("DEAR-USDT-SWAP", 2000.0),
        ("CHEAP-USDT-SWAP", 1000.0),
        ("NOPRICE-USDT-SWAP", None),
    ]
    assert vendor.calls() == [
        "www.okx.com/api/v5/public/instruments",
        "www.okx.com/api/v5/market/tickers",
    ]
