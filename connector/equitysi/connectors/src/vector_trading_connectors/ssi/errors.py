"""SSI FastConnect business errors translated into the closed core error table of Spec 33.

SSI answers HTTP 200 with ``{"message", "status", "data"}`` for most business failures, and real
HTTP status codes for transport-level ones. The venue ``status`` (or the ``ORDxxx``/``ERRxxx``
token in the message) is kept in ``details.venue_code`` and the scrubbed venue message in
``details.venue_message``; no token, signature, credential or account number is ever copied into
an error. Only classes from ``vector_trading.connectors.errors`` are raised.
"""

from __future__ import annotations

import re
from typing import Final, Literal

from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    ConnectorConfigError,
    ConnectorError,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)

__all__ = ["ErrorContext", "map_ssi_error", "scrub", "venue_code"]

ErrorContext = Literal["auth", "order", "cancel", "query"]

_CODE = re.compile(r"\b((?:ORD|ERR|ORE)\d{3})\b")
_QUOTA = re.compile(r"quota|too much action|rate limit", re.IGNORECASE)

#: SSI codes whose plain meaning is "the account may not trade now".
_HALT_CODES: Final = frozenset({"ORD015", "ORD026", "ORE078"})
#: The order id is gone, terminal or was never seen: reconcile, never guess a fill.
_GONE_CODES: Final = frozenset({"ORD013", "ORD014", "40014"})
_AUTH_CODES: Final = frozenset({"ERR001", "ERR002", "401"})
_UNAVAILABLE_CODES: Final = frozenset({"500", "502", "503", "504"})


def venue_code(status: int, message: str) -> str:
    """The venue's own code: the ``ORDxxx`` token when present, else the numeric status."""
    found = _CODE.search(message)
    if found is not None:
        return found.group(1)
    return str(status)


def scrub(message: str, values: tuple[str, ...] = ()) -> str:
    """Replace the account number and any caller-supplied secret in a venue message."""
    text = message
    for value in values:
        if value:
            text = text.replace(value, "***")
    return text


def map_ssi_error(
    *,
    status: int,
    message: str,
    context: ErrorContext,
    retry_after: float | None = None,
    secrets: tuple[str, ...] = (),
) -> ConnectorError:
    """Build the normalized error for one SSI failure; the caller raises it."""
    code = venue_code(status, message)
    text = scrub(message, secrets)
    details = {"venue_code": code, "venue_message": text}

    if _QUOTA.search(message) or status == 429:
        return RateLimited(
            f"SSI rate-limited this account ({code}). Wait {retry_after or 1.0:g} s and retry.",
            retry_after=retry_after or 1.0,
        )
    if code in _UNAVAILABLE_CODES or status in (500, 502, 503, 504):
        return VenueUnavailable(
            f"SSI is unavailable ({code}: {text}). Retry after the venue recovers.",
            retry_after=retry_after,
        )
    if context == "auth" or code in _AUTH_CODES:
        return AuthFailed(
            f"SSI rejected the connection keys or the authentication code ({code}). "
            "Check the ConsumerID and ConsumerSecret, then request a new code."
        )
    if code in _HALT_CODES:
        return AccountHalted(
            f"SSI refuses order entry for this account ({code}: {text}). "
            "Ask SSI why the trading account or channel is blocked, then resume.",
            reason=code,
        )
    if context == "cancel" and (code in _GONE_CODES or "not exist" in text.lower()):
        return UnknownOrderState(
            f"SSI has no open order to cancel ({code}: {text}). "
            "Reconcile with open_orders and fills_since; do not resubmit the order."
        )
    if context == "query":
        lowered = text.lower()
        if code in {"204", "ORD025"} or "not opened" in lowered or "not exist" in lowered:
            return ConnectorConfigError(
                f"SSI did not accept the configured account ({code}: {text}). "
                "Sign in again with the number of one of your SSI cash trading accounts.",
                field="account_no",
                details=details,
            )
        return VenueUnavailable(
            f"SSI refused the query ({code}: {text}). Check the account and retry."
        )
    return OrderRejected(
        f"SSI rejected the order ({code}: {text}). Fix the request or the account, then resubmit.",
        venue_code=code,
        retryable=False,
        details={"venue_message": text},
    )
