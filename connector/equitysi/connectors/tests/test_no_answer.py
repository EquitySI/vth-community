"""DNSE cannot be reached: what the live connector ``dnse`` says of a sign-in, a read, a plan, an order
and a cancel. No request leaves the process."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from bench import BENCHES
from vector_trading.connectors.models import Environment

from vector_trading_connectors._dnse import testing
from vector_trading_connectors.dnse.live import DnseLive

BENCH = BENCHES["dnse"]


class TestNoAnswer(testing.NoAnswerCase):
    connector_class = DnseLive
    environment = Environment.LIVE


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError])
def test_through_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[httpx.TransportError]
) -> None:
    monkeypatch.setattr(os, "fsync", lambda _descriptor: None)  # many homes; no wait for the disk
    homes = iter(range(1000))
    worth = {"max_order_value": BENCH.desk.price * BENCH.desk.qty, "caps_currency": "VND"}

    def new_home() -> tuple[testing.BrokenLine, Any]:
        line = testing.BrokenLine(BENCH.mock())
        return line, BENCH.serve(tmp_path / str(next(homes)), line.mock, line.handler)

    asyncio.run(
        testing.through_the_service_without_an_answer(
            new_home,
            lambda vth: vth.add_account(BENCH.target, environment="LIVE", **worth),
            (None, *BENCH.steps),
            lambda vth: vth.enable_live(BENCH.target, **worth),
            BENCH.target,
            BENCH.desk.order("c-1"),
            error,
        )
    )
