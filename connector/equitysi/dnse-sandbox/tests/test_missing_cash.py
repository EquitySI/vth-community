"""A cash figure that DNSE does not send: `dnse-sandbox` names it and never shows zero."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from _kit.desk import DESKS, fields_of, stand_in
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService

from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing

DESK = DESKS["dnse"]
TARGET = f"{DnseSandbox.id}:main"


class TestCash(testing.CashCase):
    connector_class = DnseSandbox


def test_the_account_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    line = testing.BalancesLine(stand_in(DESK, testing, Environment.SANDBOX))

    def process() -> ConnectorService:
        return ConnectorService(
            tmp_path,
            clock=line.mock.clock,
            overrides={DnseSandbox.id: fields_of(DESK, testing)},
            connectors={DnseSandbox.id: DnseSandbox},
            demo_transport=httpx.MockTransport(line.handler),
            order_proof=lambda _id, _cls: None,
        )

    async def sign_in() -> None:
        async with process() as service:
            service.add_account(TARGET, environment="SANDBOX")
            await service.auth(TARGET)
            await service.auth(TARGET, {"otp_type": "email_otp", "passcode": testing.OTP_CODE})

    asyncio.run(sign_in())
    testing.the_account_command_names_a_missing_field(monkeypatch, tmp_path, line, process, TARGET)
