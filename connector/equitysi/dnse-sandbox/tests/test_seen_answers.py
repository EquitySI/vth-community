"""`dnse-sandbox` on answers in the shape that DNSE's sandbox sent on 28 December 2026, with made-up values
(`_dnse/NOTES.md`, "What the sandbox answers")."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
from _kit.desk import DESKS, fields_of
from vector_trading.connectors.service import ConnectorService

from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing

DESK = DESKS["dnse"]
TARGET = f"{DnseSandbox.id}:main"


def test_the_sandbox_answers_in_its_real_shape() -> None:
    mock = testing.DnseMock(as_seen=True)
    asyncio.run(testing.the_sandbox_answers_in_its_real_shape(DnseSandbox, mock, DESK.order("c-1")))


def test_the_sandbox_through_the_service(tmp_path: Path) -> None:
    tape = testing.SeenTape(testing.DnseMock(as_seen=True))

    def process() -> ConnectorService:
        return ConnectorService(
            tmp_path,
            clock=tape.mock.clock,
            overrides={DnseSandbox.id: fields_of(DESK, testing)},
            connectors={DnseSandbox.id: DnseSandbox},
            demo_transport=httpx.MockTransport(tape.handler),
            order_proof=lambda _id, _cls: None,
        )

    def add(vth: Any) -> None:
        worth = DESK.price * DESK.qty
        vth.add_account(TARGET, environment="SANDBOX", max_order_value=worth, caps_currency="VND")

    code = {"otp_type": "email_otp", "passcode": testing.OTP_CODE}
    asyncio.run(
        testing.the_sandbox_through_the_service(
            process, add, (None, code), lambda _vth: None, TARGET, DESK.order("c-1"), tape
        )
    )
