"""DNSE cannot be reached: what `dnse-sandbox` says of a sign-in, a read, a plan, an order and a cancel."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from _kit.desk import DESKS, fields_of, stand_in
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService

from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing

DESK = DESKS["dnse"]
TARGET = f"{DnseSandbox.id}:main"


class TestNoAnswer(testing.NoAnswerCase):
    connector_class = DnseSandbox


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
def test_through_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[httpx.TransportError]
) -> None:
    monkeypatch.setattr(os, "fsync", lambda _descriptor: None)  # many homes; no wait for the disk
    homes = iter(range(1000))

    def new_home() -> tuple[testing.BrokenLine, ConnectorService]:
        line = testing.BrokenLine(stand_in(DESK, testing, Environment.SANDBOX))
        return line, ConnectorService(
            tmp_path / str(next(homes)),
            clock=line.mock.clock,
            overrides={DnseSandbox.id: fields_of(DESK, testing)},
            connectors={DnseSandbox.id: DnseSandbox},
            demo_transport=httpx.MockTransport(line.handler),
            order_proof=lambda _id, _cls: None,
        )

    def add(vth: Any) -> None:
        worth = DESK.price * DESK.qty
        vth.add_account(TARGET, environment="SANDBOX", max_order_value=worth, caps_currency="VND")

    email = {"otp_type": "email_otp"}
    steps = (None, email, {**email, "passcode": testing.OTP_CODE})

    asyncio.run(
        testing.through_the_service_without_an_answer(
            new_home, add, steps, lambda _vth: None, TARGET, DESK.order("c-1"), error
        )
    )
