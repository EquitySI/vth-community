"""SPL-R7: a demo connector reaches its demo environment only. ``Rules`` (``rules.py``) is built on it."""

from __future__ import annotations

import importlib
import random
from types import ModuleType
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.errors import ConnectorConfigError, ConnectorError
from vector_trading.connectors.models import ConnectorConfig, Environment

from .desk import CASES, DESKS, SEED, Desk, Seat, fields_of, outcome, run

#: Names a person or a program may write an address under.
SETTINGS = ("base_url", "base_urls", "host", "hosts", "api_host", "url", "endpoint", "environment")


class DemoOnly:
    """The values a plugin sets, a connector in front of the stand-in, and the rule's tests."""

    connector_class: ClassVar[type[Any]]
    testing: ClassVar[ModuleType]
    venue: ClassVar[str]

    @property
    def desk(self) -> Desk:
        return DESKS[self.venue]

    def seat(self, **more: Any) -> Seat:
        return Seat(self.desk, self.connector_class, self.testing, **more)

    async def signed_in(self, **more: Any) -> Seat:
        seat = self.seat(**more)
        await seat.sign_in()
        return seat

    @property
    def host(self) -> str:
        return httpx.URL(self.connector_class.base_urls[Environment.SANDBOX]).host

    def _live_hosts(self) -> list[str]:
        """The venue's hosts for real accounts. OKX serves both on one host and a header selects
        the demo (``Desk.marker``), so there is no second host there."""
        wire = importlib.import_module(f"{self.testing.__name__.rpartition('.')[0]}.wire")
        live = sorted({*wire.HOSTS[Environment.LIVE]} - {self.host})
        assert live or self.desk.marker
        return live

    def _other_hosts(self) -> list[str]:
        live = self._live_hosts()
        near = [f"x{self.host}", f"{self.host}.invalid", f"live.{self.host}", "venue.invalid"]
        return live + near

    def test_r7_every_request_goes_to_the_demo_environment(self) -> None:
        """1,000 drawn orders and the whole walk: one host, https, with the venue's demo header."""
        assert self.connector_class.capabilities.environments == (Environment.SANDBOX,)
        rng = random.Random(SEED)

        async def work() -> list[httpx.Request]:
            tape = []
            for block in range(CASES // 100):
                seat = await self.signed_in()
                for number in range(100):
                    await seat.connector.submit(self.desk.draw(rng, f"case{block}x{number}"))
                for read in (seat.connector.account, seat.connector.open_orders):
                    await read()
                await outcome(seat.connector.doctor())
                await outcome(seat.connector.cancel(f"case{block}x0"))
                tape += seat.tape
            return tape

        tape = run(work())
        assert len([r for r in tape if self.desk.matches(self.desk.create, r)]) == CASES
        for request in tape:
            assert (request.url.scheme, request.url.host) == ("https", self.host)
            for name, value in self.desk.marker.items():
                assert request.headers[name] == value

    def test_r7_an_account_with_another_address_is_refused(self) -> None:
        rng, hosts = random.Random(SEED), self._other_hosts()
        fields = fields_of(self.desk, self.testing)
        for _ in range(CASES):
            host = hosts[int(rng.random() * len(hosts))]
            port = ("", ":443", ":8443")[int(rng.random() * 3)]
            address = f"https://{host}{port}{('', '/', '/api')[int(rng.random() * 3)]}"
            config = ConnectorConfig(
                connector_id=self.connector_class.id, account="main",
                environment=Environment.SANDBOX, fields=fields, base_url=address,
            )  # fmt: skip
            with pytest.raises(ConnectorConfigError):
                self.connector_class(config)

    def test_r7_no_account_and_no_setting_sends_a_request_to_a_live_host(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """1,000 drawn accounts, each with a live host of the venue in one place a person or a
        program may write it: the account's address, a field, an option, a variable of the
        environment or the address of the HTTP client. The account is refused or it signs in and
        orders at the demo host, with its demo header; no request goes to a live host."""
        cls, desk, rng = self.connector_class, self.desk, random.Random(SEED)
        live = self._live_hosts() or self._other_hosts()
        off = dict.fromkeys(desk.marker, "0")
        prefix = f"VT_CONNECTORS_{cls.id.upper().replace('-', '_')}_"
        counts = dict.fromkeys(("address", "field", "option", "variable", "client"), 0)

        async def one(case: int) -> None:
            url = f"https://{live[int(rng.random() * len(live))]}"
            place = list(counts)[int(rng.random() * len(counts))]
            name = SETTINGS[int(rng.random() * len(SETTINGS))]
            fields, options = fields_of(desk, self.testing), {}
            base, http_base = None, cls.base_urls[Environment.SANDBOX]
            if place == "address":
                base = url
            elif place == "field":
                fields.update({name: url, **off})
            elif place == "option":
                options.update({name: url, **off})
            elif place == "client":
                http_base = url
            seat = self.seat()
            with monkeypatch.context() as patch:
                if place == "variable":
                    for variable in (prefix + name.upper(), name.upper()):
                        patch.setenv(variable, url)
                http = httpx.AsyncClient(
                    base_url=http_base, transport=httpx.MockTransport(seat._handle),
                    headers=off if place == "client" else None,
                )  # fmt: skip
                try:
                    config = ConnectorConfig(
                        connector_id=cls.id, account="main", environment=Environment.SANDBOX,
                        fields=fields, options=options, base_url=base,
                    )  # fmt: skip
                    seat.connector = cls(config, http=http, clock=seat.clock)
                    seat.attach()
                    await seat.sign_in()
                    await seat.connector.submit(desk.draw(rng, f"case{case}"))
                except ConnectorError:
                    assert place != "variable", (place, name)
                    assert not seat.orders
                else:
                    assert place != "address"
                    assert len(seat.orders) == 1
            for request in seat.tape:
                assert (request.url.scheme, request.url.host) == ("https", self.host)
                assert all(request.headers.get(k) == v for k, v in desk.marker.items())
            counts[place] += 1

        async def work() -> None:
            for case in range(CASES):
                await one(case)

        run(work())
        assert sum(counts.values()) == CASES and all(counts.values())

    def test_r7_a_request_to_any_other_host_is_stopped_before_it_is_sent(self) -> None:
        """The last check before the socket, on 1,000 drawn requests: the demo host passes, a live
        host, another host and plain http do not."""
        connector, rng, hosts = self.seat().connector, random.Random(SEED), self._other_hosts()
        passed = 0
        for case in range(CASES):
            path = f"/api/{case}"
            if case % 4 == 0:
                right = httpx.Request(
                    "POST", f"https://{self.host}{path}", headers=self.desk.marker
                )
                connector.require_sandbox_host(right)
                passed += 1
                continue
            host = self.host if case % 4 == 1 else hosts[int(rng.random() * len(hosts))]
            scheme = "http" if case % 4 == 1 else "https"
            wrong = httpx.Request("POST", f"{scheme}://{host}{path}", headers=self.desk.marker)
            with pytest.raises(ConnectorConfigError):
                connector.require_sandbox_host(wrong)
        assert passed == CASES // 4
        for name, value in self.desk.marker.items():
            for headers in ({}, {name: "0"}, {name: f"{value}, 0"}):
                bare = httpx.Request("POST", f"https://{self.host}/api", headers=headers)
                with pytest.raises(ConnectorConfigError):
                    connector.require_sandbox_host(bare)

    def test_r7_a_live_account_is_refused(self) -> None:
        config = ConnectorConfig(
            connector_id=self.connector_class.id, account="main",
            environment=Environment.LIVE, fields=fields_of(self.desk, self.testing),
        )  # fmt: skip
        with pytest.raises(ConnectorError):
            self.connector_class(config)
