"""The sandbox proof of `bybit-sandbox` (`_kit/proof.py`): recorded answers here, and Bybit demo trading
only when a person runs it (`docs/SANDBOX_PROOF.md`)."""

from __future__ import annotations

from _kit.proof_case import Proof
from _kit.venue import Wire, crypto
from vector_trading.connectors.models import Environment
from vth.community_equitysi.bybit_sandbox import BybitSandbox
from vth.community_equitysi.bybit_sandbox._bybit import testing

(LIVE,) = BybitSandbox.hosts[Environment.LIVE]


class TestSandboxProof(Proof):
    venue = crypto(
        BybitSandbox,
        "api-demo.bybit.com",
        "BTCUSDT",
        Wire(
            create=("POST", r"/v5/order/create"),
            cancel=("POST", r"/v5/order/cancel"),
            orders=r"/v5/order/.*",
            carrier="json",
            keys=("symbol", "side", "orderType", "price", "qty"),
            words=("Buy", "Limit"),
        ),
    )
    desk = "bybit"
    testing = testing
    refused_urls = (
        (f"https://{LIVE}/v5/market/time", "sandbox host"),
        ("http://api-demo.bybit.com/v5/market/time", "sandbox host"),
        ("https://api-demo.bybit.com:8443/v5/market/time", "sandbox host"),
    )
