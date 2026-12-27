"""The sandbox proof of `binance-sandbox` (`_kit/proof.py`): recorded answers here, and the Spot
Testnet only when a person runs it (`docs/SANDBOX_PROOF.md`). `binance-demo` has no scenario: a person
checks it by hand, as that page says."""

from __future__ import annotations

from _kit.proof_case import Proof
from _kit.venue import Wire, crypto
from vth.community_equitysi.binance_demo import BinanceSandbox
from vth.community_equitysi.binance_demo._binance import testing


class TestTestnetProof(Proof):
    venue = crypto(
        BinanceSandbox,
        "testnet.binance.vision",
        "BTCUSDT",
        Wire(
            create=("POST", r"/api/v3/order"),
            cancel=("DELETE", r"/api/v3/order"),
            orders=r"/api/v3/(order|openOrders)",
            carrier="query",
            keys=("symbol", "side", "type", "price", "quantity"),
            words=("BUY", "LIMIT"),
        ),
    )
    desk = "binance"
    testing = testing
    refused_urls = (
        ("https://demo-api.binance.com/api/v3/time", "sandbox host"),
        ("http://testnet.binance.vision/api/v3/time", "sandbox host"),
        ("https://testnet.binance.vision:8443/api/v3/time", "sandbox host"),
    )
