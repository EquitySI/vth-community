"""The plugin as a person has it: installed, found by vth, an account added, one order, removed.

``Functional`` writes the package into a folder as pip leaves it (its files, ``RECORD``, the entry point
and ``direct_url.json`` of the official repository at a made-up commit) and starts new Python
processes with that folder on their path, a scratch home and the venue's stand-in in place of the
network. ``python functional.py <json>`` is that process: it uses the connector service that every
vth command uses, prints one JSON object and opens no connection.
"""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, Final

COMMIT: Final = "1234567890abcdef1234567890abcdef12345678"
_CACHES: Final = ("__pycache__", "*.pyc", "*.egg-info")


def install(project: Path, site: Path) -> str:
    """Write the package of ``project`` into ``site`` as pip leaves it; its distribution name."""
    stated = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))["project"]
    name, version = stated["name"], stated["version"]
    shutil.copytree(
        project / "src", site, ignore=shutil.ignore_patterns(*_CACHES), dirs_exist_ok=True
    )
    info = site / f"{name.replace('.', '_').replace('-', '_')}-{version}.dist-info"
    info.mkdir()
    lines = [f"{key} = {value}" for key, value in _entry_points(stated).items()]
    source = {"url": _repository(), "vcs_info": {"vcs": "git", "commit_id": COMMIT}}
    texts = {
        "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        "entry_points.txt": "\n".join(["[vector_trading.connectors]", *lines, ""]),
        "direct_url.json": json.dumps(source),
    }
    for file, text in texts.items():
        (info / file).write_text(text, encoding="utf-8")
    record = io.StringIO()
    rows = csv.writer(record, lineterminator="\n")
    for path in sorted(p for p in site.rglob("*") if p.is_file()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
        stamp = f"sha256={digest.rstrip(b'=').decode()}"
        rows.writerow([path.relative_to(site).as_posix(), stamp, path.stat().st_size])
    rows.writerow([f"{info.name}/RECORD", "", ""])
    (info / "RECORD").write_text(record.getvalue(), encoding="utf-8")
    return str(name)


def _repository() -> str:
    """The official plugin repository, as the core names it."""
    from vector_trading.connectors.install_proof import official_repositories

    (found,) = (url for url in official_repositories() if url.endswith("/vth-community"))
    return found


def _entry_points(stated: dict[str, Any]) -> dict[str, str]:
    points: dict[str, str] = stated["entry-points"]["vector_trading.connectors"]
    return points


# ------------------------------------------------------------------ the new process


async def _call(call: Any) -> Any:
    from vector_trading.connectors.errors import ConnectorError

    try:
        return await call
    except ConnectorError as exc:
        return {"error": exc.code, "details": {k: str(v) for k, v in exc.details.items()}}


async def _use(asked: dict[str, Any]) -> dict[str, Any]:
    """What a person does with the account, through ``ConnectorService``."""
    import httpx
    from vector_trading.connectors import install_proof
    from vector_trading.connectors.demo_guard import ORDER_ROWS, Right
    from vector_trading.connectors.models import Environment
    from vector_trading.connectors.service import ConnectorService

    kit = importlib.import_module(f"{asked['kit']}.desk")
    testing = importlib.import_module(asked["testing"])
    desk = kit.DESKS[asked["venue"]]
    connector_id, package = asked["connector"], asked["package"]
    target = f"{connector_id}:main"
    mock = kit.stand_in(desk, testing, Environment.SANDBOX)
    tape: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        tape.append(request)
        response: httpx.Response = mock.handler(request)
        return response

    def proof(_connector_id: str, cls: type) -> str | None:
        """The core's own proof of the install; only the catalog copy is made up."""
        commits = {COMMIT: None} if asked["listed"] else {}
        return install_proof.problem(cls, package, lambda _package: commits)

    def orders() -> int:
        return sum(desk.matches(desk.create, request) for request in tape)

    cap = desk.price * desk.qty
    limits: dict[str, Any] = {
        "max_order_value": cap, "max_orders_per_day": 5, "max_notional_per_day": cap * 5,
        "caps_currency": desk.currency,
    }  # fmt: skip
    fields = kit.fields_of(desk, testing)
    said: dict[str, Any] = {}
    async with ConnectorService(
        Path(asked["home"]), clock=mock.clock if desk.venue == "dnse" else mock.client_clock,
        overrides={connector_id: fields}, demo_transport=httpx.MockTransport(handle),
        order_proof=proof,
    ) as service:  # fmt: skip
        if asked["add"]:
            service.add_account(target, environment="SANDBOX", **limits)
        said["account"] = service.get_account(target)
        served = service._connector_class(connector_id, Environment.SANDBOX)
        said["module"] = served.__module__
        if not asked["order"]:
            return said

        async def sign_in() -> dict[str, Any]:
            result: dict[str, Any] = await service.auth(target)
            if result["step"] is None:
                return result
            await service.auth(target, {"otp_type": "email_otp"})
            passcode = {"otp_type": "email_otp", "passcode": testing.OTP_CODE}
            result = await service.auth(target, passcode)
            return result

        said["orders"], said["sign in"] = 0, await _call(sign_in())
        if "error" in said["sign in"]:
            return said
        said["snapshot"] = await service.account_snapshot(target)
        said["instruments"] = len(await service.instruments(target))
        if ORDER_ROWS[connector_id].right is Right.AFTER_ENABLE and asked["listed"]:
            said["before enable"] = await _call(
                service.submit(target, desk.order("early"), dry_run=False)
            )
            said["orders before enable"] = orders()
            service.enable_live(target, **limits)
        order = desk.order("one")
        said["plan"] = await _call(service.submit(target, order, dry_run=True))
        said["orders after the plan"] = orders()
        large = desk.order("large", qty=desk.qty * 2)
        said["large"] = await _call(service.submit(target, large, dry_run=False))
        said["orders after the large one"] = orders()
        said["sent"] = await _call(service.submit(target, order, dry_run=False))
        said["orders"] = orders()
        if "error" in said["sent"]:
            return said
        said["again"] = await _call(service.submit(target, order, dry_run=False))
        said["orders after the repeat"] = orders()
        said["open"] = [row["client_order_id"] for row in await service.open_orders(target)]
        said["cancelled"] = await _call(service.cancel(target, "one"))
        said["cancels"] = sum(desk.matches(desk.cancel, request) for request in tape)
        said["open after"] = [row["client_order_id"] for row in await service.open_orders(target)]
        said["removed"] = await service.remove_account(target)
        said["accounts"] = service.accounts()
    said["hosts"] = sorted({f"{r.url.scheme}://{r.url.host}" for r in tape})
    said["marked"] = all(
        request.headers.get(name) == value
        for request in tape for name, value in desk.marker.items()
    )  # fmt: skip
    return said


def main() -> None:
    def closed(event: str, _args: tuple[Any, ...]) -> None:
        if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            raise RuntimeError("this test opens no connection")

    sys.addaudithook(closed)
    print(json.dumps(asyncio.run(_use(json.loads(sys.argv[1]))), default=str))


# ------------------------------------------------------------------ the test


class Functional:
    """Subclass it as ``Test<Name>`` for each connector and set the values."""

    venue: ClassVar[str]
    connector_id: ClassVar[str]
    host: ClassVar[str]
    #: The import package of the plugin and the name of its private copy.
    module: ClassVar[str]
    copy: ClassVar[str]
    #: The module of the connector's class.
    class_module: ClassVar[str]
    #: The folder of the entry.
    project: ClassVar[Path]

    def _run(self, tmp_path: Path, site: Path | None, **asked: Any) -> dict[str, Any]:
        """One new process; ``site`` is the folder with the installed plugin."""
        kit = Path(__file__).resolve().parent
        paths = [str(kit.parent), *([str(site)] if site is not None else [])]
        testing = f"{self.module}.{self.copy}.testing"
        if site is None:
            testing = f"vector_trading.connectors.venues.{self.venue}.testing"
        request = {
            "venue": self.venue, "connector": self.connector_id, "home": str(tmp_path / "home"),
            "kit": kit.name, "testing": testing, "package": self._package(),
            "listed": True, "add": False, "order": True, **asked,
        }  # fmt: skip
        env = {
            **os.environ, "HOME": str(tmp_path), "VT_HOME": str(tmp_path / "home"),
            "PYTHONPATH": os.pathsep.join(paths), "PYTHONDONTWRITEBYTECODE": "1",
        }  # fmt: skip
        for name in [name for name in env if name.startswith(("VT_CONNECTORS", "VT_DEMO"))]:
            del env[name]
        done = subprocess.run(
            [sys.executable, "-P", str(Path(__file__).resolve()), json.dumps(request)],
            capture_output=True, text=True, timeout=120, env=env, cwd=tmp_path,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr[-3000:]
        answer: dict[str, Any] = json.loads(done.stdout.splitlines()[-1])
        return answer

    def _package(self) -> str:
        text = (self.project / "pyproject.toml").read_text("utf-8")
        return str(tomllib.loads(text)["project"]["name"])

    def _check_the_order(self, said: dict[str, Any]) -> None:
        assert said["module"] == self.class_module
        assert said["snapshot"]["environment"] == "SANDBOX" and said["instruments"] > 0
        assert said["orders after the plan"] == 0  # a plan sends nothing
        assert "error" in said["large"] and said["orders after the large one"] == 0  # the cap
        assert said["sent"]["ack"]["duplicate"] is False and said["orders"] == 1
        assert said["again"]["ack"]["duplicate"] is True
        assert said["orders after the repeat"] == 1
        assert said["open"] == ["one"]
        assert said["cancels"] == 1 and said["open after"] == []
        assert said["accounts"] == []
        assert said["hosts"] == [f"https://{self.host}"] and said["marked"]
        if "before enable" in said:
            assert "error" in said["before enable"] and said["orders before enable"] == 0

    def test_install_add_an_account_order_repeat_cancel_and_remove(self, tmp_path: Path) -> None:
        site = tmp_path / "site"
        assert install(self.project, site) == self._package()
        self._check_the_order(self._run(tmp_path, site, add=True))

    def test_a_package_the_catalog_does_not_list_sends_no_order(self, tmp_path: Path) -> None:
        site = tmp_path / "site"
        install(self.project, site)
        said = self._run(tmp_path, site, add=True, listed=False)
        # DNSE's sign-in is a write of its own, so there the account cannot even sign in.
        refused = said["sign in"] if self.venue == "dnse" else said["sent"]
        assert refused["error"] == "CONNECTOR_HALTED" and said["orders"] == 0

    def test_an_account_of_the_cores_connector_works_here_and_keeps_its_cap(
        self, tmp_path: Path
    ) -> None:
        import importlib.util

        import pytest

        core = f"vector_trading.connectors.venues.{self.venue}.testing"
        if importlib.util.find_spec(core.rpartition(".")[0]) is None:
            pytest.skip("this core has no venue code any more")
        before = self._run(tmp_path, None, add=True, order=False)
        assert before["module"].startswith("vector_trading.connectors.venues.")
        site = tmp_path / "site"
        install(self.project, site)
        after = self._run(tmp_path, site, add=False)
        assert Decimal(after["account"]["max_order_value"]) == Decimal(
            before["account"]["max_order_value"]
        )
        self._check_the_order(after)


if __name__ == "__main__":
    main()
