"""LIV-R5: the update from 0.1.2 to 0.2.1 as a person has it, and the update of the core with it.

0.1.2 takes the venue code of the core, which the core at ``CORE_REVISION`` has no more. So 0.1.2 runs
on the last core that has it, by its commit (``core_with_venues`` in ``conftest.py``), and 0.2.1 runs on
that core and on the installed one.

Each step is a new Python process that sees the installed package, the core and its dependencies and
nothing else. The package lies in a folder as pip leaves it, from a listed commit of the plugin
repository; the home holds the copy of the plugin catalog that vth keeps, so the core proves the
install by itself, as it does for a person. 0.1.2 is ``fixtures/connectors-0.1.2``: the files of its
release without the tests, with the core's venue package written as ``CORE_VENUES``; ``release``
puts it back and compares the files with the digest of the release. Keys are made up, the venue is
its stand-in, and a process that would open a connection fails.
"""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import importlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

PACKAGE: Final = "vector-trading-connectors"
FOLDER: Final = "connector/equitysi/connectors"
PROJECT: Final = Path(__file__).resolve().parents[1]
BEFORE: Final = PROJECT / "tests" / "fixtures" / "connectors-0.1.2"
#: Version, commit: that of 0.1.2 is its release, that of the new version is made up.
COMMITS: Final = {"0.1.2": "46003d5d9051d730526df4f31551d94aa117c3a9", "0.2.1": "5504" * 10}
#: The files of 0.1.2 in the fixture as its commit has them: path and content, in order.
RELEASED: Final = "46d3219e43701178f6ae8cd357f2901beb3b108bfc2c30b54bcca76a3cb21210"
VENUES: Final = ("binance", "bybit", "dnse", "okx")
LIVE_IDS: Final = ["binance", "bybit", "dnse", "okx", "ssi"]


# ------------------------------------------------------------------ the new process


async def _said(call: Any) -> Any:
    from vector_trading.connectors.errors import ConnectorError

    try:
        return await call
    except ConnectorError as exc:
        return {"error": exc.code, "details": {k: str(v) for k, v in exc.details.items()}}


async def _use(asked: dict[str, Any]) -> dict[str, Any]:
    """One account of one venue, through the service that every vth command uses."""
    import httpx
    from _kit import desk as kit
    from vector_trading.connectors.models import Environment
    from vector_trading.connectors.service import ConnectorService

    testing = importlib.import_module(asked["testing"])
    desk = kit.DESKS[asked["venue"]]
    target, mock = f"{desk.venue}:main", kit.stand_in(desk, testing, Environment.LIVE)
    tape: list[httpx.Request] = []

    def network(request: httpx.Request) -> httpx.Response:
        tape.append(request)
        response: httpx.Response = mock.handler(request)
        return response

    def orders() -> int:
        return sum(desk.matches(desk.create, request) for request in tape)

    cap = desk.price * desk.qty
    caps: dict[str, Any] = {
        "max_order_value": cap,
        "max_orders_per_day": 5,
        "max_notional_per_day": cap * 5,
        "caps_currency": desk.currency,
    }
    said: dict[str, Any] = {}
    async with ConnectorService(
        Path(os.environ["VT_HOME"]),
        clock=mock.clock if desk.venue == "dnse" else mock.client_clock,
        overrides={desk.venue: kit.fields_of(desk, testing)},
        demo_transport=httpx.MockTransport(network),
    ) as service:
        if asked["add"]:
            service.add_account(target, environment="LIVE", **caps)
        said["account"] = service.get_account(target)
        signed_in = await _said(service.auth(target))
        if desk.venue == "dnse" and not signed_in.get("authenticated"):
            for step in ({}, {"passcode": testing.OTP_CODE}):
                signed_in = await _said(service.auth(target, {"otp_type": "email_otp", **step}))
        said["sign in"] = signed_in
        if asked["enable"]:
            said["enabled"] = await _said(_enable(service, target, caps))
            said["account"] = service.get_account(target)
        said["sent"], said["orders"] = {}, {}
        for order_id in asked["order"]:
            before = orders()
            order = desk.order(order_id)
            said["sent"][order_id] = await _said(service.submit(target, order, dry_run=False))
            said["orders"][order_id] = orders() - before
        large = desk.order("large", qty=desk.qty * 2)
        before = orders()
        said["sent"]["large"] = await _said(service.submit(target, large, dry_run=False))
        said["orders"]["large"] = orders() - before
        served = service._connector_class(desk.venue, Environment.LIVE)
        said["module"], said["base"] = served.__module__, served.__mro__[1].__module__
        said["file"] = sys.modules[served.__module__].__file__
    said["hosts"] = sorted({f"{r.url.scheme}://{r.url.host}" for r in tape})
    return said


async def _enable(service: Any, target: str, caps: dict[str, Any]) -> Any:
    """``enable_live`` as a call that ``_said`` can wait for."""
    return service.enable_live(target, **caps)


def _load() -> dict[str, Any]:
    """What the core finds: the live connectors of the package, and what it could not load."""
    from vector_trading.connectors import registry
    from vector_trading.connectors.models import Environment

    found = {
        connector_id: (cls.name, cls.__module__)
        for (connector_id, environment), cls in registry.discover().items()
        if environment is Environment.LIVE and connector_id in LIVE_IDS
    }
    wire = [name for name in sys.modules if name.startswith("vector_trading.connectors.venues.")]
    return {
        "found": found,
        "broken": [str(item) for item in registry.broken()],
        "core venues": sorted({name.split(".")[3] for name in wire} & set(VENUES)),
    }


def main() -> None:
    def closed(event: str, _args: tuple[Any, ...]) -> None:
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            raise RuntimeError("this test opens no connection")

    sys.addaudithook(closed)
    asked = json.loads(sys.argv[1])
    sys.path[:0] = asked["path"]
    said = _load() if asked["venue"] is None else asyncio.run(_use(asked))
    print(json.dumps(said, default=str))


# ------------------------------------------------------------------ the install


def release(folder: Path) -> Path:
    """The files of release 0.1.2 in ``folder``, byte for byte."""
    digest = hashlib.sha256()
    for path in sorted(p for p in BEFORE.rglob("*") if p.is_file() and p.suffix != ".pyc"):
        name = path.relative_to(BEFORE)
        content = path.read_bytes().replace(b"CORE_VENUES", b"vector_trading.connectors.venues")
        digest.update(name.as_posix().encode() + b"\0" + content + b"\0")
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    assert digest.hexdigest() == RELEASED
    return folder


def install(project: Path, site: Path, commit: str | None = None) -> str:
    """Write the package of ``project`` into ``site`` as pip leaves it, in place of the one that is
    there; its version."""
    shutil.rmtree(site, ignore_errors=True)
    stated = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))["project"]
    version = str(stated["version"])
    no_caches = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info")
    shutil.copytree(project / "src", site, ignore=no_caches)
    info = site / f"vector_trading_connectors-{version}.dist-info"
    info.mkdir()
    points = stated["entry-points"]["vector_trading.connectors"]
    source = {
        "url": _repository().url,
        "vcs_info": {"vcs": "git", "commit_id": commit or COMMITS[version]},
        "subdirectory": FOLDER,
    }
    texts = {
        "METADATA": f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: {version}\n",
        "entry_points.txt": "[vector_trading.connectors]\n"
        + "".join(f"{key} = {value}\n" for key, value in points.items()),
        "direct_url.json": json.dumps(source),
    }
    for name, text in texts.items():
        (info / name).write_text(text, encoding="utf-8")
    record = io.StringIO()
    rows = csv.writer(record, lineterminator="\n")
    for path in sorted(p for p in site.rglob("*") if p.is_file()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
        stamp = f"sha256={digest.rstrip(b'=').decode()}"
        rows.writerow([path.relative_to(site).as_posix(), stamp, path.stat().st_size])
    rows.writerow([f"{info.name}/RECORD", "", ""])
    (info / "RECORD").write_text(record.getvalue(), encoding="utf-8")
    return version


def _catalog(home: Path) -> None:
    """The copy of the plugin catalog that vth keeps in ``home``, with both versions listed."""
    repository = _repository()
    versions = [
        {"version": version, "commit": commit, "yanked": False}
        for version, commit in COMMITS.items()
    ]
    entry = {
        "id": "equitysi.connectors", "kind": "connector", "owner": "equitysi",
        "name": "connectors", "package": PACKAGE, "title": "Venue connectors",
        "tier": "official", "latest": "0.2.1", "versions": versions,
        "summary": "Live connectors.", "tags": ["broker"], "license": "MIT",
        "support_url": f"{repository.url}/issues", "hosts": ["https://api.binance.com"],
    }  # fmt: skip
    text = json.dumps(
        {
            "schema": "vth.plugin.catalog.v3",
            "revision": 1,
            "generated_at": "2026-01-01T00:00:00Z",
            "entries": [entry],
        }
    )
    state = {
        "url": repository.url, "text": text, "etag": None, "checked": 0.0, "attempted": 0.0,
        "digest": hashlib.sha256(text.encode()).hexdigest()[:16], "error": None,
    }  # fmt: skip
    folder = home / ".vector-trading" / "plugins" / "cache"
    folder.mkdir(parents=True)
    (folder / "github.json").write_text(json.dumps(state), encoding="utf-8")


def _repository() -> Any:
    """The official plugin repository, as the core names it."""
    from vector_trading.services.plugin_sources import registry

    return next(source for source in registry.sources() if source.id == "github")


def _installed_core() -> Path:
    spec = importlib.util.find_spec("vector_trading")
    assert spec is not None and spec.origin is not None
    return Path(spec.origin).parent


class Computer:
    """A scratch home with the package installed, on the installed core or on the one of ``core``."""

    def __init__(self, folder: Path, core: Path | None = None) -> None:
        self.home, self.site, self.deps = folder / "home", folder / "site", folder / "deps"
        self.home.mkdir(parents=True)
        _catalog(self.home)
        self.deps.mkdir()
        for entry in map(Path, sys.path):
            if entry.name in ("site-packages", "dist-packages"):
                for item in entry.iterdir():
                    ours = item.name.startswith(("vector_trading_connectors", "__editable__"))
                    link = self.deps / item.name
                    if not ours and item.suffix != ".pth" and not link.exists():
                        link.symlink_to(item)
        own = self.deps / "vector_trading"
        own.unlink(missing_ok=True)
        if core is None:
            own.symlink_to(_installed_core())
            return
        own.mkdir()
        for item in (*core.iterdir(), *_installed_core().glob("_core.*")):
            if not (own / item.name).exists():
                (own / item.name).symlink_to(item)

    def core_venues(self) -> set[str]:
        """The venues whose code this computer's core has."""
        folder = self.deps / "vector_trading" / "connectors" / "venues"
        return {item.name for item in folder.iterdir()} & set(VENUES)

    def run(self, venue: str | None = None, **asked: Any) -> dict[str, Any]:
        """One new process; ``-S`` keeps the package that this suite runs from out of it."""
        version = next(self.site.glob("*.dist-info")).name.split("-")[1].removesuffix(".dist")
        testing = f"vector_trading_connectors._{venue}.testing"
        if version.startswith("0.1."):  # that package takes the wire code of the core
            testing = f"vector_trading.connectors.venues.{venue}.testing"
        request = {
            "venue": venue, "testing": testing, "add": False, "enable": False, "order": [],
            "path": [str(self.site), str(PROJECT / "tests"), str(self.deps)], **asked,
        }  # fmt: skip
        env = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith(("VT_", "PYTHON"))
        }
        env |= {
            "HOME": str(self.home),
            "VT_HOME": str(self.home / ".vector-trading"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        done = subprocess.run(
            [sys.executable, "-S", "-P", str(Path(__file__).resolve()), json.dumps(request)],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            cwd=self.home,
        )
        assert done.returncode == 0, done.stderr[-3000:]
        answer: dict[str, Any] = json.loads(done.stdout.splitlines()[-1])
        return answer


# ------------------------------------------------------------------ the tests


def _caps(account: dict[str, Any]) -> dict[str, Any]:
    kept = {name: account[name] for name in account if name.startswith(("max_", "caps_"))}
    return {**kept, "live_enabled": account["live_enabled"]}


def _with_the_installed_core(before: Computer, folder: Path) -> Computer:
    """The home of ``before`` on a computer with the installed core, no package installed yet."""
    computer = Computer(folder)
    shutil.rmtree(computer.home)
    shutil.copytree(before.home, computer.home)
    return computer


def _update(folder: Path, venue: str, old: Path, *, core_too: bool) -> None:
    """0.1.2 on the ``old`` core, then 0.2.1 on the same core or, with ``core_too``, on the
    installed one."""
    from _kit.desk import DESKS

    desk, computer = DESKS[venue], Computer(folder, old)
    assert computer.core_venues() == set(VENUES)
    assert install(release(computer.home.parent / "0.1.2"), computer.site) == "0.1.2"
    before = computer.run(venue, add=True, enable=True, order=["b-7"])
    assert before["base"].startswith(f"vector_trading.connectors.venues.{venue}.")
    assert before["sent"]["b-7"]["ack"]["duplicate"] is False
    assert before["orders"] == {"b-7": 1, "large": 0}
    assert Decimal(before["account"]["max_order_value"]) == desk.price * desk.qty

    if core_too:
        computer = _with_the_installed_core(computer, folder / "new")
        assert computer.core_venues() == set()
    assert install(PROJECT, computer.site) == "0.2.1"
    after = computer.run(venue, order=["b-7", "b-8"])
    assert after["base"] == f"vector_trading_connectors._{venue}.base"
    assert Path(after["file"]).is_relative_to(computer.site)
    # The account, its caps and ``enable`` are those of before; nothing was given again.
    assert after["account"] == before["account"]
    assert _caps(after["account"])["live_enabled"] is True
    # The id that 0.1.2 sent is not sent again; a new one is sent once; the cap still holds.
    assert after["sent"]["b-7"]["ack"]["duplicate"] is True
    assert after["sent"]["b-8"]["ack"]["duplicate"] is False
    assert after["sent"]["large"]["details"]["guard"] == "order_value"
    assert after["orders"] == {"b-7": 0, "b-8": 1, "large": 0}
    assert after["hosts"] == before["hosts"]
    assert len(after["hosts"]) == 1


def test_the_release_that_is_updated_is_that_of_the_commit(tmp_path: Path) -> None:
    """``release`` checks the digest; in a clone with the history the files are compared too."""
    import pytest

    folder, git = release(tmp_path), shutil.which("git")
    for path in (p for p in folder.rglob("*") if p.is_file()):
        name = f"{COMMITS['0.1.2']}:{FOLDER}/{path.relative_to(folder).as_posix()}"
        shown = subprocess.run([git or "git", "show", name], capture_output=True, cwd=PROJECT)
        if shown.returncode != 0:
            pytest.skip("this clone has not the commit of 0.1.2")
        assert shown.stdout == path.read_bytes(), name


def test_r5_the_update_keeps_the_binance_account_and_sends_no_id_again(
    tmp_path: Path, core_with_venues: Path
) -> None:
    _update(tmp_path, "binance", core_with_venues, core_too=False)


def test_r5_the_update_keeps_the_dnse_account_and_sends_no_id_again(
    tmp_path: Path, core_with_venues: Path
) -> None:
    _update(tmp_path, "dnse", core_with_venues, core_too=False)


def test_r5_the_same_update_with_a_core_without_venue_code(
    tmp_path: Path, core_with_venues: Path
) -> None:
    for venue in ("binance", "dnse"):
        _update(tmp_path / venue, venue, core_with_venues, core_too=True)


def test_r5_an_id_that_was_never_sent_is_an_order(tmp_path: Path) -> None:
    """The other side of the rule: on a home without the record of 0.1.2 ``b-7`` is sent, so it is
    that record, and not the stand-in, that stops it after the update."""
    computer = Computer(tmp_path)
    install(PROJECT, computer.site)
    said = computer.run("binance", add=True, enable=True, order=["b-7"])
    assert said["sent"]["b-7"]["ack"]["duplicate"] is False
    assert said["orders"] == {"b-7": 1, "large": 0}


def test_the_update_enables_no_account(tmp_path: Path, core_with_venues: Path) -> None:
    """Not that of the package, and not that of the core after it."""
    old = Computer(tmp_path, core_with_venues)
    install(release(tmp_path / "0.1.2"), old.site)
    before = old.run("binance", add=True, order=["b-7"])
    install(PROJECT, old.site)
    after = old.run("binance", order=["b-7"])
    new = _with_the_installed_core(old, tmp_path / "new")
    install(PROJECT, new.site)
    for said in (before, after, new.run("binance", order=["b-7"])):
        assert _caps(said["account"]) == _caps(before["account"])
        assert said["account"]["live_enabled"] is False
        assert said["sent"]["b-7"]["details"]["guard"] == "live_enabled"
        assert said["orders"] == {"b-7": 0, "large": 0}


def test_all_five_connectors_load_with_a_core_without_venue_code(
    tmp_path: Path, core_with_venues: Path
) -> None:
    computer = Computer(tmp_path / "new")
    assert computer.core_venues() == set()
    assert install(PROJECT, computer.site) == "0.2.1"
    said = computer.run()
    assert sorted(said["found"]) == LIVE_IDS
    assert said["broken"] == []
    assert said["core venues"] == []
    # With the older core they load too.
    old = Computer(tmp_path / "old", core_with_venues)
    install(PROJECT, old.site)
    assert old.run()["found"] == said["found"]
    # 0.1.2 serves none on the installed core, which names the update.
    install(release(tmp_path / "0.1.2"), computer.site)
    said = computer.run()
    assert said["found"] == {}
    (problem,) = said["broken"]
    assert "vector-trading-connectors 0.1.2 needs 0.2.0 or later" in problem


def test_a_commit_that_the_catalog_does_not_list_places_no_order(tmp_path: Path) -> None:
    computer = Computer(tmp_path)
    install(PROJECT, computer.site, commit="0" * 40)
    said = computer.run("binance", add=True, enable=True, order=["b-7"])
    assert "error" in said["sent"]["b-7"]
    assert said["orders"] == {"b-7": 0, "large": 0}


if __name__ == "__main__":
    main()
