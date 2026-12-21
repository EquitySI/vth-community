"""The contract of the source (`check_source`), one load over the fixture, offline, and the native
bar check against its Python stand-in."""

from __future__ import annotations

import json
import tomllib
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from vector_trading.extensions.contracts import DownloadRequest, Http
from vector_trading.extensions.testing import check_frame, check_source
from vth.community_kimnt93 import demo_cpp
from vth.community_kimnt93.demo_cpp import VendorSource

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "check.json").read_text())


def vendor(request: httpx.Request) -> httpx.Response:
    """The fixture's answer; any other request is refused (no network in a test)."""
    for answer in FIXTURE["responses"]:
        if str(request.url).startswith(answer["url"]):
            return httpx.Response(answer["status"], json=answer["json"])
    raise httpx.ConnectError("no fixture answers this request", request=request)


def request() -> DownloadRequest:
    asked = FIXTURE["request"]
    return DownloadRequest(
        VendorSource.id,
        asked["market"],
        asked["symbols"],
        asked["interval"],
        datetime.fromisoformat(asked["start"]),
        datetime.fromisoformat(asked["end"]),
    )


def test_the_source_meets_the_contract() -> None:
    check_source(VendorSource)


def test_load_returns_the_dataset_frame_without_the_malformed_bar() -> None:
    http = Http(transport=httpx.MockTransport(vendor), retries=0)
    frame = VendorSource(http).load(request(), None)
    assert check_frame(frame) == []
    assert frame.height == 3
    assert frame["symbol"].to_list() == ["BTCUSD"] * 3


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    ("bar", "want"),
    [
        ((100.0, 102.0, 99.0, 101.0, 20.0), True),
        ((100.0, 100.0, 100.0, 100.0, 0.0), True),
        ((100.0, 98.0, 99.0, 101.0, 20.0), False),
        ((103.0, 102.0, 99.0, 101.0, 20.0), False),
        ((100.0, 102.0, 99.0, 98.0, 20.0), False),
        ((0.0, 102.0, 0.0, 101.0, 20.0), False),
        ((100.0, 102.0, 99.0, 101.0, -1.0), False),
        ((NAN, 102.0, 99.0, 101.0, 20.0), False),
        ((100.0, INF, 99.0, 101.0, 20.0), False),
    ],
)
def test_the_bar_check(bar: tuple[float, float, float, float, float], want: bool) -> None:
    assert demo_cpp._valid_bar(*bar) is want
    assert demo_cpp.valid_bar(*bar) is want  # the C++ module when built, else the stand-in


def test_the_class_names_the_hosts_of_its_manifest() -> None:
    manifest = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]["vth"]["hosts"]
    assert VendorSource.hosts is not None
    assert list(VendorSource.hosts) == manifest
