"""The package as core sees it: manifest, entry point, conformance and the hosts it contacts."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from vector_trading.extensions.manifest import parse_package_manifest
from vector_trading.extensions.testing import check_source
from vector_trading.services.sources.base import SOURCE_CONTRACT_REVISION

import vth_data_hyperliquid
from vth_data_hyperliquid import HyperliquidSource

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
HOSTS = ["api.hyperliquid.xyz"]


def test_the_manifest_is_a_valid_source_manifest() -> None:
    manifest = parse_package_manifest(PYPROJECT.read_text(encoding="utf-8"))
    assert manifest.kind == "dataset"
    assert (
        manifest.contract_revision
        == SOURCE_CONTRACT_REVISION
        == HyperliquidSource.contract_revision
    )
    assert list(manifest.hosts) == HOSTS
    assert manifest.credentials == ()
    assert manifest.sends


def test_the_one_entry_point_names_the_source_class() -> None:
    entry_points = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["entry-points"]
    assert entry_points == {
        "vector_trading.sources": {"hyperliquid": "vth_data_hyperliquid:HyperliquidSource"}
    }
    assert HyperliquidSource.id == "hyperliquid"


def test_the_source_passes_the_conformance_suite() -> None:
    check_source(HyperliquidSource)


def test_the_source_names_its_markets() -> None:
    assert [m.id for m in HyperliquidSource.markets] == ["perp-usdc", "spot-usdc"]
    assert [m.suffix for m in HyperliquidSource.markets] == [".PERP", ""]
    assert all(m.intervals == ("1m", "1d") for m in HyperliquidSource.markets)


def test_the_code_contacts_only_the_hosts_the_manifest_names() -> None:
    text = Path(vth_data_hyperliquid.__file__).read_text(encoding="utf-8")
    contacted = sorted(set(re.findall(r"https?://([a-z0-9.-]+)", text)))
    assert contacted == sorted(HOSTS)


def test_the_class_names_the_hosts_of_its_manifest() -> None:
    manifest = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]["vth"]["hosts"]
    assert HyperliquidSource.hosts is not None
    assert list(HyperliquidSource.hosts) == manifest == HOSTS
