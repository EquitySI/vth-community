"""HTTP, RSA signing and the two SSI access tokens.

SSI's sample client keeps two tokens from ``AccessToken``: a read token obtained without an
authentication code (queries) and a trading token obtained with one (signed place/cancel calls).
The same ``isSave`` flag tells SSI to keep the authentication code, which is what makes a silent
8-hour renewal possible. This class uses the HTTP client that the core passes and owns the token
pair and the error decoding; the connector owns the auth plan and the pending step.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import httpx
from vector_trading.connectors.errors import ConnectorConfigError, VenueUnavailable

from .errors import ErrorContext, map_ssi_error
from .models import token_expiry
from .signing import PrivateKey, encode_body

__all__ = ["API", "BASE_URL", "SsiTransport"]

logger = logging.getLogger(__name__)

BASE_URL: Final = "https://fc-tradeapi.ssi.com.vn"
STREAM_URL: Final = "wss://fc-tradehub.ssi.com.vn"  # documented; this card polls, no stream
API: Final = "/api/v2/Trading/"
ACCESS_TOKEN: Final = API + "AccessToken"
GET_OTP: Final = API + "GetOTP"
NEW_ORDER: Final = API + "NewOrder"
CANCEL_ORDER: Final = API + "CancelOrder"
ORDER_BOOK: Final = API + "orderBook"
CASH_BALANCE: Final = API + "cashAcctBal"
STOCK_POSITION: Final = API + "stockPosition"

_TOKEN_LIFETIME: Final = timedelta(hours=8)
_TOKEN_MARGIN: Final = timedelta(minutes=5)


def _iso_z(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return max(float(raw), 0.1)
    except ValueError:
        return None


def _no_client() -> ConnectorConfigError:
    """The core's error ``no_client``. It is imported here, not above: a core without it must still
    load this package and its other connectors."""
    try:
        from vector_trading.connectors.base import no_client
    except ImportError:
        return ConnectorConfigError(
            "connector 'ssi' uses the HTTP client that vth passes, and this vth passes none. "
            "Update vth, then connect the account again."
        )
    return no_client("ssi")


class SsiTransport:
    """One SSI HTTP session: the client, the read/trade token pair and response decoding."""

    def __init__(
        self,
        *,
        base_url: str,
        account_no: Callable[[], str],
        consumer_id: Callable[[], str],
        consumer_secret: Callable[[], str],
        key: Callable[[], PrivateKey],
        clock: Callable[[], datetime],
        request_headers: Callable[[Mapping[str, str] | None], dict[str, str]],
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._account_no = account_no
        self._consumer_id = consumer_id
        self._consumer_secret = consumer_secret
        self._key = key
        self._clock = clock
        self._request_headers = request_headers
        self._client = http
        self._tokens: dict[str, str] = {}
        self._expires: dict[str, datetime] = {}
        self._saved_code = False

    # ------------------------------------------------------------------ lifecycle

    async def open(self) -> None:
        """Take the HTTP client that the core passed; it makes none and sends nothing."""
        if self._client is None or self._client.is_closed:
            raise _no_client()

    async def close(self) -> None:
        """Forget every token; the core closes its client."""
        self._tokens.clear()
        self._expires.clear()
        self._saved_code = False

    # ------------------------------------------------------------------ token state

    @property
    def saved_code(self) -> bool:
        """Whether SSI accepted ``isSave`` and can renew without an authentication code."""
        return self._saved_code

    def forget_saved_code(self) -> None:
        """Record that SSI refused a no-code renewal, so ``doctor()`` stops claiming it is saved."""
        self._saved_code = False

    def expires_at(self, kind: str) -> datetime | None:
        """The venue-issued expiry of the token, when one is stored."""
        return self._expires.get(kind)

    def expired(self, kind: str) -> bool:
        """Whether the token is missing or inside the five-minute renewal margin."""
        expires = self._expires.get(kind)
        if kind not in self._tokens or expires is None:
            return True
        return self._clock() + _TOKEN_MARGIN >= expires

    def fresh(self) -> bool:
        """Whether both tokens exist and neither is close to expiry."""
        return not self.expired("read") and not self.expired("trade")

    def token(self, kind: str) -> str | None:
        """The stored token, or ``None`` when there is none."""
        return self._tokens.get(kind)

    # ------------------------------------------------------------------ token requests

    async def get_otp(self) -> None:
        """Ask SSI to send an OTP for the SMS/Email methods."""
        await self.send(
            "POST",
            GET_OTP,
            context="auth",
            payload={
                "consumerID": self._consumer_id(),
                "consumerSecret": self._consumer_secret(),
            },
        )

    async def request_read_token(self, two_factor: str) -> None:
        """Obtain the query token; no authentication code is sent (``isSave`` is false)."""
        await self._request_token("read", code=None, two_factor=two_factor, save=False)

    async def request_trade_token(self, code: str | None, two_factor: str) -> None:
        """Obtain the signed-call token; SSI saves the code when ``code`` is supplied."""
        await self._request_token("trade", code=code, two_factor=two_factor, save=True)

    async def renew(self, two_factor: str) -> None:
        """Renew the pair without a human; raises ``AuthFailed`` when SSI wants a code."""
        await self.request_trade_token(None, two_factor)
        await self.request_read_token(two_factor)

    async def _request_token(
        self, kind: str, *, code: str | None, two_factor: str, save: bool
    ) -> None:
        payload: dict[str, Any] = {
            "consumerID": self._consumer_id(),
            "consumerSecret": self._consumer_secret(),
            "twoFactorType": int(two_factor),
            "isSave": save,
        }
        if code is not None:
            payload["code"] = code
        body = await self.send("POST", ACCESS_TOKEN, context="auth", payload=payload)
        data = self.data(body)
        token = data.get("accessToken")
        if not isinstance(token, str) or not token:
            raise VenueUnavailable(
                "SSI answered the token request without an access token. Check the key and retry."
            )
        expires = token_expiry(token) or self._clock() + _TOKEN_LIFETIME
        self._tokens[kind] = token
        self._expires[kind] = expires
        if kind == "trade":
            self._saved_code = True
        logger.debug("ssi %s token expires at %s", kind, _iso_z(expires))

    # ------------------------------------------------------------------ requests

    async def send(
        self,
        method: str,
        path: str,
        *,
        context: ErrorContext,
        params: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
        token: str | None = None,
        signed: bool = False,
    ) -> dict[str, Any]:
        """One call; when ``signed`` the exact body bytes are signed into ``X-Signature``."""
        if self._client is None or self._client.is_closed:
            raise VenueUnavailable("the SSI HTTP client is closed. Connect the account again.")
        extra = {"Accept": "application/json"}
        if token is not None:
            extra["Authorization"] = f"Bearer {token}"
        content: bytes | None = None
        signature: str | None = None
        if payload is not None:
            content = encode_body(payload)
            extra["Content-Type"] = "application/json"
            if signed:
                signature = self._key().sign(content)
                extra["X-Signature"] = signature
        headers = self._request_headers(extra)
        try:
            response = await self._client.request(
                method, self._base + path, params=params, content=content, headers=headers
            )
        except httpx.TimeoutException:
            raise VenueUnavailable(
                "SSI did not answer in time. The order may have executed; reconcile with "
                "open_orders and fills_since before retrying.",
            ) from None
        except httpx.HTTPError as exc:
            raise VenueUnavailable(
                f"SSI is unreachable ({type(exc).__name__}). Check the network and retry."
            ) from None
        logger.debug("ssi %s %s -> %s", method, path, response.status_code)
        return self._decode(response, context, secrets=self._secrets(token, signature))

    def _secrets(self, token: str | None, signature: str | None) -> tuple[str, ...]:
        """Values a venue message must never echo: account, token, signature and consumer secret."""
        values = [self._account_no()]
        if token:
            values.append(token)
        if signature:
            values.append(signature)
            values.append(signature.upper())
        with contextlib.suppress(ConnectorConfigError):
            values.append(self._consumer_secret())
        return tuple(values)

    def _decode(
        self,
        response: httpx.Response,
        context: ErrorContext,
        secrets: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        try:
            document: Any = json.loads(response.text, parse_float=Decimal)
        except ValueError:
            document = None
        if isinstance(document, dict):
            raw_status = document.get("status")
            body_status = (
                int(raw_status)
                if isinstance(raw_status, int) and not isinstance(raw_status, bool)
                else None
            )
            message = document.get("message")
            text = message if isinstance(message, str) else ""
            if body_status == 200 and response.status_code < 400:
                return document
            if response.status_code >= 400:
                status = response.status_code
            elif body_status is not None and body_status != 200:
                status = body_status
            else:
                raise VenueUnavailable(
                    "SSI answered with neither a 200 status nor an error code. Retry later."
                )
            raise map_ssi_error(
                status=status,
                message=text,
                context=context,
                retry_after=_retry_after(response),
                secrets=secrets,
            )
        if response.status_code >= 400 or response.status_code == 204:
            raise map_ssi_error(
                status=response.status_code,
                message="",
                context=context,
                retry_after=_retry_after(response),
                secrets=secrets,
            )
        raise VenueUnavailable(
            "SSI answered with a body the connector could not read. Retry later; if it repeats, "
            "check https://guide.ssi.com.vn for a changed response shape."
        )

    @staticmethod
    def data(body: Mapping[str, Any]) -> Mapping[str, Any]:
        """The envelope's ``data`` object, or ``VenueUnavailable`` when the shape changed."""
        data = body.get("data")
        if not isinstance(data, dict):
            raise VenueUnavailable(
                "SSI answered without the expected data object. Retry later; the venue may have "
                "changed the response shape."
            )
        return data
