"""The contract of the source (`check_source`) and one load over the fixture, offline."""

from __future__ import annotations

import json
import tomllib
from datetime import datetime
from pathlib import Path

import httpx
from vector_trading.extensions.contracts import DownloadRequest, Http
from vector_trading.extensions.testing import check_frame, check_source
from vth.community_your_login.my_dataset import VendorSource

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


def test_load_returns_the_dataset_frame() -> None:
    http = Http(transport=httpx.MockTransport(vendor), retries=0)
    frame = VendorSource(http).load(request(), None)
    assert check_frame(frame) == []
    assert frame.height == 3
    assert frame["symbol"].to_list() == ["BTCUSD"] * 3


def test_the_class_names_the_hosts_of_its_manifest() -> None:
    manifest = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]["vth"]["hosts"]
    assert VendorSource.hosts is not None
    assert list(VendorSource.hosts) == manifest
