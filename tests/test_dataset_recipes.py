"""The official dataset recipes (``dataset/equitysi/*``, PLG-32) run through the core's own install
front, ``plugin_datasets.install_dataset``, as ``vth plugins install equitysi/<name>`` runs them.

Each committed ``dataset.json`` is the fixture: the core checks it (``check_recipe``), resolves its
symbols (a ``group`` is read from the source) and runs the download job into the dataset named
like the entry. The vendor is served by ``httpx.MockTransport`` in the answer shapes the core's
``dnse``, ``binance`` and ``yahoo`` sources read, so nothing opens a socket. Only the read of the
recipe from git is replaced: the file is the one in this checkout.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import polars as pl
import pytest
from vector_trading.services import plugin_datasets, plugin_install
from vector_trading.services.settings import load_settings
from vector_trading.services.sources import Http
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource

ROOT = Path(__file__).resolve().parent.parent
RECIPES = sorted(ROOT.glob("dataset/equitysi/*/src/dataset.json"))
#: The hosts PLG-32 names; a recipe reaches no other.
CARD_HOSTS = {
    "https://api.dnse.com.vn",
    "https://data-api.binance.vision",
    "https://query1.finance.yahoo.com",
}
#: The VN30 group as the vendor serves it (the real list is read when the recipe runs).
VN30 = ["ACB", "FPT", "HPG", "VCB", "VNM"]
DAYS = 3


def _bars(start: int, end: int, step: int) -> list[int]:
    """The bar starts of the last ``DAYS`` days of ``[start, end)``, every ``step`` seconds."""
    now = int(datetime.now(UTC).timestamp())
    first = max(start, min(end, now) - DAYS * 86_400)
    return list(range(first - first % step, min(end, now), step))


class Vendor:
    """DNSE, Binance spot and Yahoo chart, each in the shape its core source reads."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path, q = request.url.host, request.url.path, request.url.params
        if host == "api.dnse.com.vn" and path == "/chart-api/symbols":
            return httpx.Response(200, json={"symbols": VN30 if q["type"] == "VN30" else []})
        if host == "api.dnse.com.vn" and path.startswith("/chart-api/v2/ohlcs/"):
            step = 60 if q["resolution"] == "1" else 86_400
            stamps = _bars(int(q["from"]), int(q["to"]), step)
            n = len(stamps)
            return httpx.Response(
                200, json={"t": stamps, "o": [20.0] * n, "h": [21.0] * n, "l": [19.0] * n,
                           "c": [20.5] * n, "v": [100] * n},
            )  # fmt: skip
        if host == "data-api.binance.vision" and path == "/api/v3/exchangeInfo":
            return httpx.Response(200, json={"symbols": []})
        if host == "data-api.binance.vision" and path == "/api/v3/klines":
            start, end = int(q["startTime"]) // 1000, int(q.get("endTime", 2**40)) // 1000
            rows = [[t * 1000, "10", "11", "9", "10", "5"] for t in _bars(start, end, 86_400)]
            return httpx.Response(200, json=rows[: int(q.get("limit", 1000))])
        if host == "query1.finance.yahoo.com" and path.startswith("/v8/finance/chart/"):
            stamps = _bars(int(q["period1"]), int(q["period2"]), 86_400)
            n = len(stamps)
            quote = {"open": [1.0] * n, "high": [1.1] * n, "low": [0.9] * n, "close": [1.0] * n,
                     "volume": [0] * n}  # fmt: skip
            node = {"timestamp": stamps, "meta": {"gmtoffset": 0}, "indicators": {"quote": [quote]}}
            return httpx.Response(200, json={"chart": {"result": [node]}})
        raise AssertionError(f"the recipe asked for {request.url}")


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Vendor:
    served = Vendor()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(BinanceSource, "_info", {})
    monkeypatch.setattr(DnseSource, "_cache", {})

    def http(cancel: Any, log: Any) -> Http:
        return Http(httpx.MockTransport(served), cancel=cancel, log=log, sleep=lambda _s: None)

    monkeypatch.setattr(plugin_datasets, "_http", http)
    return served


def test_there_are_the_four_recipes_of_the_card() -> None:
    names = [p.parent.parent.name for p in RECIPES]
    assert names == ["crypto-majors-1d", "global-indices-1d", "vn30-1d", "vn30-basis-1m"]


@pytest.mark.parametrize("path", RECIPES, ids=lambda p: p.parent.parent.name)
def test_a_recipe_reaches_only_the_hosts_of_the_card_and_sends_no_credential(
    path: Path, vendor: Vendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = path.read_text(encoding="utf-8")
    name, version = path.parent.parent.name, json.loads(text)["version"]
    recipe = plugin_datasets.check_recipe(text, src=True)
    assert set(recipe.hosts) <= CARD_HOSTS
    assert set(json.loads(text)) == {"schema", "version", "requests", "hosts", "sends"}
    monkeypatch.setattr(plugin_install, "read_payload", lambda *_a, **_k: (text, "0" * 40))
    item = SimpleNamespace(
        id=f"equitysi/{name}", entry=SimpleNamespace(name=name),
        source=SimpleNamespace(id="community", url="https://github.com/EquitySI/vth-community"),
    )  # fmt: skip
    chosen = SimpleNamespace(
        version=version, folder=f"dataset/equitysi/{name}/src", commit="0" * 40
    )
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")})
    notices: list[str] = []
    result = plugin_datasets.install_dataset(
        item, chosen, settings=settings, dry_run=False, notice=notices.append,  # type: ignore[arg-type]
        progress=lambda *_a, **_k: None,
    )  # fmt: skip
    assert result["status"] == "changed"
    reached = {f"{r.url.scheme}://{r.url.host}" for r in vendor.requests}
    assert reached == set(recipe.hosts)
    for request in vendor.requests:
        assert not {"authorization", "cookie", "x-api-key"} & {k.lower() for k in request.headers}
    frame = pl.read_parquet(settings.data_dir / f"{name}.parquet")
    wanted = {s for r in recipe.requests for s in (r.symbols or VN30)}
    assert set(frame["symbol"].unique().to_list()) == wanted
    assert frame.height > 0 and frame["datetime"].max() <= datetime.now(UTC) + timedelta(days=1)
