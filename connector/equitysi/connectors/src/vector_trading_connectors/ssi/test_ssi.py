# ruff: noqa: S101  # a pytest module: asserts and fake test values
"""SSI auth transcript, signing and request-id tests.

Everything replays ``fixtures/`` through ``httpx.MockTransport``; nothing opens a socket. The
private key is generated per session (``testing.py``), so no credential is committed.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)

from .client import SsiConnector
from .errors import map_ssi_error
from .models import map_status, token_expiry
from .signing import encode_body
from .testing import (
    AUTH_CODE,
    CONSUMER_ID,
    CONSUMER_SECRET,
    KEY_MARKER,
    KEY_TEXT,
    MARKER,
    PUBLIC_KEY,
    login,
    make_connector,
    run,
)


def test_auth_transcript_read_token_otp_then_trade_token() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await connector.connect()
        step = await connector.auth(
            {
                "consumer_id": CONSUMER_ID,
                "consumer_secret": CONSUMER_SECRET,
                "private_key": KEY_TEXT,
            }
        )
        assert step is not None
        assert step.id == "challenge"
        assert step.expires_at is not None
        assert mock.read_types == [1]
        assert not connector.authenticated
        # SMS OTP needs GetOTP first; the step stays pending with a hint.
        again = await connector.auth({"method": "SMS OTP"})
        assert again is not None
        assert again.id == "challenge"
        assert again.hint
        assert mock.otp_requests == 1
        assert not connector.authenticated
        assert await connector.auth({"method": "SMS OTP", "code": AUTH_CODE}) is None
        assert connector.authenticated
        assert mock.trade_types == [1]
        assert connector.next_step() is None

    run(body())


def test_challenge_expiry_restarts_the_plan() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await connector.connect()
        step = await connector.auth(
            {
                "consumer_id": CONSUMER_ID,
                "consumer_secret": CONSUMER_SECRET,
                "private_key": KEY_TEXT,
            }
        )
        assert step is not None
        mock.expire_challenge()
        with pytest.raises(ChallengeExpired) as caught:
            await connector.auth({"method": "Smart OTP", "code": AUTH_CODE})
        assert caught.value.code == "CONNECTOR_CHALLENGE_EXPIRED"
        pending = connector.next_step()
        assert pending is not None
        assert pending.id == "credentials"

    run(body())


def test_refresh_uses_the_saved_code_and_never_prompts() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        first = connector._transport.token("trade")  # the test proves renewal
        mock.advance(timedelta(hours=8))
        assert await connector.refresh() is True
        assert connector.authenticated
        assert connector._transport.token("trade") != first
        assert await connector.account() is not None

    run(body())


def test_refresh_without_a_saved_code_raises_auth_required_with_the_challenge() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        mock.forget_saved_code()
        mock.advance(timedelta(hours=9))
        with pytest.raises(AuthRequired) as caught:
            await connector.refresh()
        step = caught.value.details["step"]
        assert step["id"] == "challenge"
        assert {field["name"] for field in step["fields"]} == {"method", "code"}
        assert not connector.authenticated
        pending = connector.next_step()
        assert pending is not None
        assert pending.id == "challenge"
        assert connector._transport.saved_code is False
        checks = {check.name: check for check in await connector.doctor()}
        assert checks["auth_code_saved"].ok is False

    run(body())


def test_a_pin_login_uses_type_zero_for_silent_refresh() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await connector.connect()
        step = await connector.auth(
            {
                "consumer_id": CONSUMER_ID,
                "consumer_secret": CONSUMER_SECRET,
                "private_key": KEY_TEXT,
            }
        )
        assert step is not None
        assert await connector.auth({"method": "PIN", "code": AUTH_CODE}) is None
        assert mock.trade_types == [0]
        mock.advance(timedelta(hours=8))
        assert await connector.refresh() is True
        assert mock.trade_types == [0, 0]

    run(body())


def test_auth_5xx_is_unavailable_and_the_secret_is_scrubbed() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await connector.connect()
        mock.echo_next_token_secret()
        with pytest.raises(VenueUnavailable) as caught:
            await connector.auth(
                {
                    "consumer_id": CONSUMER_ID,
                    "consumer_secret": CONSUMER_SECRET,
                    "private_key": KEY_TEXT,
                }
            )
        assert caught.value.exit_code == 5
        assert CONSUMER_SECRET not in str(caught.value)
        assert CONSUMER_SECRET not in json.dumps(caught.value.to_dict())
        assert "***" in str(caught.value)

    run(body())


def test_expired_token_renews_transparently_for_a_query() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        mock.advance(timedelta(hours=8, minutes=30))
        snapshot = await connector.account()
        assert snapshot.currency == "VND"

    run(body())


def test_signature_is_pkcs1_v1_5_sha256_over_the_exact_body() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        order = OrderRequest(
            client_order_id="sign-1",
            symbol=instrument.symbol,
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("100"),
            limit_price=Decimal("100000"),
        )
        await connector.submit(order)
        assert mock.last_signed_body is not None
        assert mock.last_signature is not None
        # The bytes signed are exactly the bytes sent.
        assert mock.last_order_body is not None
        assert encode_body(mock.last_order_body) == mock.last_signed_body
        signature = bytes.fromhex(mock.last_signature)
        assert len(signature) == 256
        assert mock.last_signature == mock.last_signature.lower()
        PUBLIC_KEY.public_key().verify(
            signature, mock.last_signed_body, padding.PKCS1v15(), hashes.SHA256()
        )
        tampered = bytearray(mock.last_signed_body)
        tampered[0] ^= 0x01
        with pytest.raises(InvalidSignature):
            PUBLIC_KEY.public_key().verify(
                signature, bytes(tampered), padding.PKCS1v15(), hashes.SHA256()
            )

    run(body())


def test_request_id_is_eight_digits_stable_and_distinct() -> None:
    from .orders import request_id_for

    first = request_id_for("order-a")
    assert first == request_id_for("order-a")
    assert len(first) == 8
    assert first.isdigit()
    assert first != request_id_for("order-b")
    assert request_id_for("order-a", 1) != first


def test_request_id_collision_uses_the_next_salt(monkeypatch: pytest.MonkeyPatch) -> None:
    connector, _ = make_connector()
    sequence = iter(["00000001", "00000001", "00000002"])

    def fake(client_order_id: str, salt: int = 0) -> str:
        return next(sequence)

    monkeypatch.setattr("vector_trading_connectors.ssi.orders.request_id_for", fake)
    assert connector._orders._request_id("a") == "00000001"
    assert connector._orders._request_id("b") == "00000002"


def test_market_and_non_day_orders_are_refused_locally() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.submit(
                OrderRequest(
                    client_order_id="m-1",
                    symbol="SSI",
                    side=Side.BUY,
                    type=OrderType.MARKET,
                    qty=Decimal("100"),
                )
            )
        assert caught.value.field == "type"
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.submit(
                OrderRequest(
                    client_order_id="m-2",
                    symbol="SSI",
                    side=Side.BUY,
                    type=OrderType.LIMIT,
                    qty=Decimal("100"),
                    limit_price=Decimal("100000"),
                    tif=TimeInForce.GTC,
                )
            )
        assert caught.value.field == "tif"
        assert mock.writes == 0

    run(body())


def test_live_only_and_no_sandbox_host() -> None:
    connector, _ = make_connector()
    assert type(connector).contract_revision == 2
    assert Environment.LIVE in type(connector).capabilities.environments
    assert Environment.SANDBOX not in type(connector).capabilities.environments
    config = ConnectorConfig(
        connector_id="ssi",
        account="main",
        environment=Environment.SANDBOX,
        fields={"consumer_id": CONSUMER_ID, "consumer_secret": CONSUMER_SECRET},
        options={"account_no": "ACCOUNT-PLACEHOLDER"},
    )
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        SsiConnector(config)
    assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
    assert caught.value.details["served"] == ["LIVE"]
    assert caught.value.details["install"] is None


def test_token_expiry_is_eight_hours_ahead() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        token = connector._transport.token("trade")
        assert token is not None
        expires = token_expiry(token)
        assert expires is not None
        assert expires == mock.clock() + timedelta(hours=8)

    run(body())


def test_fixtures_are_sanitized() -> None:
    from pathlib import Path

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "accessToken":
                    assert value == "***"
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    directory = Path(__file__).parent / "fixtures"
    for path in sorted(directory.glob("*.json")):
        text = path.read_text(encoding="utf-8")
        assert MARKER not in text
        assert "PRIVATE KEY" not in text
        assert "eyJ" not in text  # no JWT
        assert "RSAKeyValue" not in text
        walk(json.loads(text))


def test_status_words_map_into_the_eight_states() -> None:
    assert map_status("Qu") is map_status("QU")
    assert map_status("FFPC").value == "FILLED"
    assert map_status("RJ").value == "REJECTED"
    assert map_status("NOT-A-WORD").value == "UNKNOWN"


def test_the_private_key_never_appears_in_outputs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    connector, _ = make_connector()

    async def body() -> None:
        await login(connector)
        error = map_ssi_error(
            status=400,
            message=f"ConsumerID is invalid {MARKER}",
            context="auth",
            secrets=(MARKER, CONSUMER_SECRET, KEY_TEXT),
        )
        config = connector.config
        outputs: list[str] = [
            repr(connector),
            str(connector),
            json.dumps(connector.describe()),
            json.dumps(config.to_dict()),
            repr(config),
            str(error),
            repr(error),
            json.dumps(error.to_dict()),
        ]
        for text in outputs:
            assert MARKER not in text
            assert KEY_MARKER not in text
            assert KEY_TEXT not in text
            assert CONSUMER_SECRET not in text

    run(body())
    assert MARKER not in caplog.text
    assert KEY_MARKER not in caplog.text
    assert KEY_TEXT not in caplog.text


def test_a_refused_sign_in_and_doctor_show_no_part_of_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    connector, _ = make_connector()

    async def body() -> None:
        await connector.connect()
        with pytest.raises(AuthFailed) as caught:
            await connector.auth(
                {
                    "consumer_id": CONSUMER_ID,
                    "consumer_secret": f"wrong-{MARKER}",
                    "private_key": KEY_TEXT,
                }
            )
        checks = [check.to_dict() for check in await connector.doctor()]
        for text in (str(caught.value), json.dumps(caught.value.to_dict()), json.dumps(checks)):
            assert MARKER not in text
            assert KEY_MARKER not in text

    run(body())
    assert MARKER not in caplog.text
    assert KEY_MARKER not in caplog.text
