"""The contract of the source (`check_source`) and loads through a transport that refuses every
request: the source asks for nothing."""

from __future__ import annotations

import json
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import httpx
import polars as pl
from vector_trading.extensions.contracts import DownloadRequest, Http
from vector_trading.extensions.testing import check_frame, check_source
from vth.community_equitysi.demo_dataset import DemoSource

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "check.json").read_text())


def refuse(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"the demo source asked for {request.url}")


def request(symbols: list[str] | None = None) -> DownloadRequest:
    asked = FIXTURE["request"]
    return DownloadRequest(
        DemoSource.id,
        asked["market"],
        symbols or asked["symbols"],
        asked["interval"],
        datetime.fromisoformat(asked["start"]),
        datetime.fromisoformat(asked["end"]),
    )


def load(symbols: list[str] | None = None) -> pl.DataFrame:
    http = Http(transport=httpx.MockTransport(refuse), retries=0)
    return DemoSource(http).load(request(symbols), None)


def test_the_source_meets_the_contract() -> None:
    check_source(DemoSource)


def test_load_returns_the_daily_bars_of_the_range() -> None:
    frame = load()
    assert check_frame(frame) == []
    assert frame["symbol"].to_list() == ["DEMO"] * 4
    ends = frame["datetime"].to_list()
    assert [e.replace(tzinfo=UTC) if e.tzinfo is None else e for e in ends] == [
        datetime(2025, 1, day, tzinfo=UTC) for day in (2, 3, 4, 5)
    ]


def test_the_bars_are_the_same_every_run_and_differ_by_symbol() -> None:
    first, again = load(["A", "B"]), load(["A", "B"])
    assert first.equals(again)
    closes = {s: first.filter(first["symbol"] == s)["close"].to_list() for s in ("A", "B")}
    assert closes["A"] != closes["B"]


def test_every_bar_holds_its_open_and_close() -> None:
    frame = load(["X", "Y", "Z"])
    for row in frame.iter_rows(named=True):
        assert row["low"] <= min(row["open"], row["close"])
        assert row["high"] >= max(row["open"], row["close"])
        assert row["volume"] > 0


def test_the_class_names_the_hosts_of_its_manifest() -> None:
    manifest = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]["vth"]["hosts"]
    assert manifest == ["data.demo.invalid"]
    assert DemoSource.hosts is not None
    assert list(DemoSource.hosts) == manifest
