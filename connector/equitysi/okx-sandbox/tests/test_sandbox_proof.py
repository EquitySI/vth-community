"""The sandbox proof of `okx-sandbox` (`_kit/proof.py`): recorded answers here, and OKX demo trading
only when a person runs it (`docs/SANDBOX_PROOF.md`)."""

from __future__ import annotations

from _kit.proof_case import Proof
from _kit.venue import Wire, crypto
from vth.community_equitysi.okx_sandbox import OkxSandbox
from vth.community_equitysi.okx_sandbox._okx import testing


class TestSandboxProof(Proof):
    venue = crypto(
        OkxSandbox,
        "openapi.okx.com",
        "BTC-USDT",
        Wire(
            create=("POST", r"/api/v5/trade/order"),
            cancel=("POST", r"/api/v5/trade/cancel-order"),
            orders=r"/api/v5/trade/(order|cancel-order|orders-pending)",
            carrier="json",
            keys=("instId", "side", "ordType", "px", "sz"),
            words=("buy", "limit"),
        ),
        marker={"x-simulated-trading": "1"},
    )
    desk = "okx"
    testing = testing
    refused_urls = (
        ("https://openapi.okx.com/api/v5/public/time", "marker"),
        ("http://openapi.okx.com/api/v5/public/time", "sandbox host"),
        ("https://venue.invalid/api/v5/public/time", "sandbox host"),
    )
