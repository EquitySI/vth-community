"""The package as core sees it: manifest, entry point, conformance and the hosts it contacts."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from vector_trading.extensions.manifest import parse_package_manifest
from vector_trading.extensions.testing import check_source
from vector_trading.services.sources.base import SOURCE_CONTRACT_REVISION

import vth_data_vietnam_ssi
from vth_data_vietnam_ssi import VietnamSource

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
HOSTS = ["iboard-api.ssi.com.vn", "iboard-query.ssi.com.vn"]


def test_the_manifest_is_a_valid_source_manifest() -> None:
    manifest = parse_package_manifest(PYPROJECT.read_text(encoding="utf-8"))
    assert manifest.kind == "dataset"
    assert manifest.contract_revision == SOURCE_CONTRACT_REVISION == VietnamSource.contract_revision
    assert list(manifest.hosts) == HOSTS
    assert manifest.credentials == ()
    assert manifest.sends


def test_the_one_entry_point_names_the_source_class() -> None:
    entry_points = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["entry-points"]
    assert entry_points == {
        "vector_trading.sources": {"vietnam": "vth_data_vietnam_ssi:VietnamSource"}
    }
    assert VietnamSource.id == "vietnam"


def test_the_source_passes_the_conformance_suite() -> None:
    check_source(VietnamSource)


def test_the_source_names_its_markets() -> None:
    assert {m.id for m in VietnamSource.markets} >= {"hose", "hnx", "upcom", "futures", "index"}
    assert all(m.domestic for m in VietnamSource.markets)


def test_the_code_contacts_only_the_hosts_the_manifest_names() -> None:
    text = Path(vth_data_vietnam_ssi.__file__).read_text(encoding="utf-8")
    contacted = sorted(set(re.findall(r"https?://([a-z0-9.-]+)", text)))
    assert contacted == sorted(HOSTS)


def test_the_class_names_the_hosts_of_its_manifest() -> None:
    manifest = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]["vth"]["hosts"]
    assert VietnamSource.hosts is not None
    assert list(VietnamSource.hosts) == manifest == HOSTS
