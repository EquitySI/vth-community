"""DNSE error translation into the closed core error table.

DNSE answers errors as ``{"status", "code", "message"}``. The pinned document lists ``OA-003``
(invalid input), ``OA-009`` (system error), ``OA-100`` (``otpType is not registered for this
account``) and ``INVALID_INPUT``; the gateway (Tyk) adds 401/403 for a refused key or signature and
429 with ``X-Ratelimit-Reset`` for the rate limit. ``translate`` picks the core class from the HTTP
status, the venue code and what the request was doing; nothing else here decides anything.

A message never carries a field value, a signature or the trading token: the venue's own message
goes to ``details["venue_message"]`` only when the caller has checked it holds no secret.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from vector_trading.connectors.errors import (  # type: ignore[import-untyped, unused-ignore]
    AuthFailed,
    ConnectorConfigError,
    ConnectorError,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)

__all__ = ["OTP_NOT_REGISTERED", "Context", "is_otp_not_registered", "retry_after", "translate"]

#: The venue code DNSE uses for "otpType is not registered for this account".
OTP_NOT_REGISTERED = "OA-100"
_SYSTEM_ERROR = "OA-009"


class Context(Enum):
    """What the failing request was doing; the same HTTP status means different things."""

    SIGNED_READ = "signed_read"
    CREDENTIALS = "credentials"
    SEND_OTP = "send_otp"
    TRADING_TOKEN = "trading_token"  # noqa: S105 - a context name
    SUBMIT = "submit"
    CANCEL = "cancel"


def retry_after(headers: Any, now: datetime) -> float:
    """Seconds to wait: ``Retry-After``, else ``X-Ratelimit-Reset`` (epoch seconds), else 1."""
    raw = headers.get("retry-after")
    if raw:
        try:
            return max(float(raw), 1.0)
        except ValueError:
            pass
    reset = headers.get("x-ratelimit-reset")
    if reset:
        try:
            return max(float(reset) - now.timestamp(), 1.0)
        except ValueError:
            pass
    return 1.0


def is_otp_not_registered(code: str | None, message: str | None) -> bool:
    """Whether the venue said the chosen OTP method is not registered on the account."""
    return code == OTP_NOT_REGISTERED or "not registered" in (message or "")


def translate(
    *,
    status: int,
    code: str | None,
    venue_message: str | None,
    context: Context,
    account: str,
    retry: float,
) -> ConnectorError:
    """The core error for one failed DNSE response; ``account`` is ``<connector>:<name>``."""
    details: dict[str, Any] = {}
    if venue_message:
        details["venue_message"] = venue_message
    where = f"account '{account}'"
    if status == 429:
        return RateLimited(
            f"DNSE rate limit reached for {where}. Wait {retry:.0f} s and retry.",
            retry_after=retry,
        )
    if status >= 500 or code == _SYSTEM_ERROR:
        return VenueUnavailable(
            f"DNSE is unavailable for {where} (HTTP {status}, {code or 'no code'}). Retry later.",
            retry_after=retry,
        )
    if context is Context.TRADING_TOKEN:
        if is_otp_not_registered(code, venue_message):
            return AuthFailed(
                f"DNSE refused the OTP method for {where}: otpType is not registered for this "
                "account. Choose the method registered in the DNSE app (email_otp or smart_otp), "
                "or register it there first.",
                details={"venue_code": code or "", "field": "otp_type"},
            )
        return AuthFailed(
            f"DNSE rejected the one-time code for {where} ({code or f'HTTP {status}'}). "
            "Request a new code and submit the step again.",
            details={"venue_code": code or ""},
        )
    if status in (401, 403):
        return AuthFailed(
            f"DNSE refused the API key or request signature for {where} (HTTP {status}). "
            "Check the API key and secret of this environment and the machine clock.",
            details={"venue_code": code or ""},
        )
    if context is Context.SEND_OTP:
        return AuthFailed(
            f"DNSE did not send the email OTP for {where} ({code or f'HTTP {status}'}). "
            "Email OTP works only when the account's second factor is Email OTP; otherwise "
            "choose smart_otp and enter the code from the DNSE app.",
            details={"venue_code": code or ""},
        )
    if context is Context.SUBMIT:
        return OrderRejected(
            f"DNSE rejected the order for {where} ({code or f'HTTP {status}'}). "
            "Check the order against the venue rules and the buying power.",
            venue_code=code or f"HTTP-{status}",
            retryable=False,
            details=details,
        )
    if context is Context.CANCEL:
        return UnknownOrderState(
            f"DNSE refused the cancel for {where} ({code or f'HTTP {status}'}). "
            "Reconcile with open_orders and fills_since."
        )
    if status == 404:
        return ConnectorConfigError(
            f"DNSE does not know the requested resource for {where} (HTTP 404). "
            "Check the symbol or sub-account.",
            details={"venue_code": code or "", **details},
        )
    return ConnectorConfigError(
        f"DNSE refused the request for {where} ({code or f'HTTP {status}'}). "
        "Check the account options and the symbol.",
        details={"venue_code": code or "", **details},
    )
