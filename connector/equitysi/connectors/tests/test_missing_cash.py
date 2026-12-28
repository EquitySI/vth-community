"""A cash figure that DNSE does not send: the live connector ``dnse`` names it and never shows zero.
No request leaves the process."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from bench import BENCHES
from vector_trading.connectors.models import Environment

from vector_trading_connectors._dnse import testing
from vector_trading_connectors.dnse.live import DnseLive

BENCH = BENCHES["dnse"]


class TestCash(testing.CashCase):
    connector_class = DnseLive
    environment = Environment.LIVE


def test_the_account_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    line = testing.BalancesLine(BENCH.mock())

    def process() -> Any:
        return BENCH.serve(tmp_path, line.mock, line.handler)

    async def sign_in() -> None:
        async with process() as service:
            service.add_account(BENCH.target, environment="LIVE")
            await BENCH.sign_in(service)

    asyncio.run(sign_in())
    testing.the_account_command_names_a_missing_field(
        monkeypatch, tmp_path, line, process, BENCH.target
    )
