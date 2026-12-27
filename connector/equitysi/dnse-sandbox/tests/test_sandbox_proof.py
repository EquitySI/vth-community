"""The sandbox proof of `dnse-sandbox` (`_kit/proof.py`): recorded answers here, and DNSE's sandbox
only when a person runs it (`docs/SANDBOX_PROOF.md`)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from _kit import proof_case
from _kit.proof import MIN_DISTANCE, ProofFailed, run_proof
from _kit.venue import Venue, Wire
from vector_trading.connectors.models import Environment, TimeInForce
from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing

(LIVE,) = DnseSandbox.hosts[Environment.LIVE]
LISTED = ("GET", "/market/instruments", 200)


class TestSandboxProof(proof_case.Proof):
    venue = Venue(
        DnseSandbox,
        "sb-openapi.dnse.com.vn",
        # UPCoM, whose daily band leaves room for the distance; HOSE's 7 % does not.
        "VGI",
        "VND",
        max_value=Decimal("20000000"),
        aim_value=Decimal("0"),
        distance=MIN_DISTANCE,
        tif=TimeInForce.DAY,
        wire=Wire(
            create=("POST", r"/accounts/[^/]+/orders"),
            cancel=("DELETE", r"/accounts/[^/]+/orders/[^/]+"),
            orders=r"/accounts/\{id\}/(orders|executions)(/\{id\})?",
            carrier="json",
            keys=("symbol", "side", "orderType", "price", "quantity"),
            words=("NB", "LO"),
            sign_in=(
                ("POST", r"/registration/send-email-otp"),
                ("POST", r"/registration/trading-token"),
            ),
        ),
    )
    desk = "dnse"
    testing = testing
    recorded_symbol = "ACB"
    # A repeat is answered from the journal. DNSE caches no instrument list, so the service's own
    # checks before that answer read it again, and the price band.
    repeat_reads = [LISTED, LISTED, ("GET", "/price/ACB/secdef", 200)]
    keeps_client_id = False
    refused_urls = (
        *(
            (f"https://{host}/accounts", "sandbox host")
            for host in (LIVE, "uat-" + LIVE, "ws-" + testing.SANDBOX_HOST)
        ),
        ("http://sb-openapi.dnse.com.vn/accounts", "sandbox host"),
    )

    def test_a_smart_otp_signs_in_without_an_email(self) -> None:
        case = self.recorded()
        case.mock._registered_otp = frozenset({"smart_otp"})
        case.environ["VT_SANDBOX_PROOF_DNSE_OTP_TYPE"] = "smart_otp"
        run_proof(self.venue, case.environ, case.run)
        assert case.mock.emails_sent == 0
        assert case.mock.tokens_minted == 1

    def test_a_price_band_without_room_stops_before_any_order(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The recorded band is far from the recorded quote: the connector refuses the order."""

        def plain(_desk: Any, stand_in: Any, _environment: Any) -> Any:
            return stand_in.DnseMock()

        monkeypatch.setattr(proof_case, "stand_in", plain)
        case = self.recorded()
        with pytest.raises(ProofFailed, match="step 'order': ORDER_REJECTED"):
            run_proof(self.venue, case.environ, case.run)
        assert case.mock.writes == 0
