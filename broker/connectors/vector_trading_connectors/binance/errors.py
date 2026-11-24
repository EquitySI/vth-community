"""Binance error code -> core connector error translation.

The table is closed: only classes from ``vector_trading.connectors.errors`` are raised and none is
added here. A message names the venue code and the fix; it never contains the venue's own ``msg``
text, a signature, a key or a URL, so no request value can reach an error.

``context`` says what the failing request was doing, because the same HTTP status means different
things: a 5xx on a read is ``VENUE_UNAVAILABLE``, but on an order write the execution status is
unknown (Binance: "do NOT treat this as a failure") and it is ``ORDER_UNKNOWN``.
"""

from __future__ import annotations

from enum import StrEnum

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

__all__ = [
    "DEFAULT_BAN_SECONDS",
    "DEFAULT_RATE_LIMIT_SECONDS",
    "Context",
    "is_duplicate_order",
    "map_error",
]

#: Used when a 429 carries no ``Retry-After``; the venue asks for a back-off, not a number.
DEFAULT_RATE_LIMIT_SECONDS = 60.0
#: Used when a 418 (IP ban) carries no ``Retry-After``; the shortest documented ban is 2 minutes.
DEFAULT_BAN_SECONDS = 120.0

#: ``-2010`` messages that mean the venue disabled trading on the account.
_TRADING_DISABLED = frozenset(
    {
        "This action is disabled on this account.",
        "This account may not place or cancel orders.",
    }
)
_DUPLICATE_MESSAGE = "Duplicate order sent."

#: Codes that say an order write may or may not have reached the matching engine.
_UNKNOWN_EXECUTION = frozenset({-1000, -1001, -1006, -1007, -1008})
#: Key, signature and permission codes.
_AUTH_CODES = frozenset({-1002, -1022, -2014, -2015})
#: Cancel/query codes that mean "no such open order".
_ORDER_GONE = frozenset({-2011, -2013, -2026})


class Context(StrEnum):
    """What the failing request was for."""

    READ = "read"
    AUTH = "auth"
    SUBMIT = "submit"
    CANCEL = "cancel"
    QUERY = "query"


def is_duplicate_order(code: int | None, message: str | None) -> bool:
    """Whether a ``-2010`` says the ``newClientOrderId`` is already in use."""
    return code == -2010 and message == _DUPLICATE_MESSAGE


def _auth_failed(code: int) -> AuthFailed:
    if code == -1022:
        return AuthFailed(
            "Binance rejected the request signature (-1022). Check the api_secret field, "
            "then authenticate again."
        )
    if code == -2014:
        return AuthFailed(
            "Binance rejected the api_key format (-2014). Paste the whole API key and retry."
        )
    return AuthFailed(
        f"Binance rejected the API key ({code}): the key, its IP allowlist or its permissions "
        "do not allow this call. Check the key exists for this environment, add this machine's "
        "IP to the key's allowlist, and enable reading (and Spot trading to place orders)."
    )


def map_error(
    status: int,
    code: int | None,
    message: str | None,
    retry_after: float | None,
    context: Context,
) -> ConnectorError:
    """Translate one Binance failure into a core error.

    ``status`` is the HTTP status, ``code`` and ``message`` come from the JSON body (``None`` when
    there is none) and ``retry_after`` from the ``Retry-After`` header. ``message`` is only
    compared with known strings; it is never copied into the result.
    """
    write = context in (Context.SUBMIT, Context.CANCEL)
    tag = "" if code is None else f" ({code})"

    if status in (418, 429) or code == -1003:
        banned = status == 418
        fallback = DEFAULT_BAN_SECONDS if banned else DEFAULT_RATE_LIMIT_SECONDS
        wait = retry_after if retry_after and retry_after > 0 else fallback
        reason = "banned this IP for sending too many requests" if banned else "rate limited us"
        return RateLimited(
            f"Binance {reason} (-1003). Wait {wait:g} seconds before the next request.",
            retry_after=wait,
        )
    if code == -1021:
        return ConnectorConfigError(
            "Binance rejected the request timestamp (-1021): this machine's clock differs from "
            "Binance's. Sync the system clock (NTP) and retry; the connector corrects for a "
            "measured offset but the offset it measured is stale or the network delay is above "
            "recv_window_ms.",
            details={"venue_code": "-1021"},
        )
    if code in _AUTH_CODES or status in (401,):
        return _auth_failed(code if code is not None else -2015)
    if code in _ORDER_GONE and context in (Context.CANCEL, Context.QUERY):
        return UnknownOrderState(
            f"Binance has no open order with that id{tag}: it is filled, canceled, expired or "
            "never reached the venue. Reconcile with open_orders and fills_since."
        )
    if status >= 500 or code in _UNKNOWN_EXECUTION:
        if write:
            return UnknownOrderState(
                f"Binance did not confirm the order request (HTTP {status}{tag}); it may have "
                "executed. Do not resend with a new id: reconcile with open_orders and "
                "fills_since."
            )
        return VenueUnavailable(
            f"Binance is unavailable (HTTP {status}{tag}). Retry later.",
            retry_after=retry_after if retry_after and retry_after > 0 else None,
        )
    if status == 403:
        return VenueUnavailable(
            "Binance blocked the request (HTTP 403, web application firewall). Slow down and "
            "retry later; avoid unusual characters in ids.",
            retry_after=retry_after
            if retry_after and retry_after > 0
            else DEFAULT_RATE_LIMIT_SECONDS,
        )
    if context is Context.SUBMIT:
        if code == -2010 and message in _TRADING_DISABLED:
            return AccountHalted(
                "Binance reports trading is disabled on this account (-2010). Contact Binance "
                "support; no order was placed.",
                reason="venue_trading_disabled",
            )
        return OrderRejected(
            f"Binance rejected the order{tag}. See details.venue_code; fix the order and use a "
            "new client_order_id.",
            venue_code=None if code is None else str(code),
            retryable=False,
        )
    if context is Context.CANCEL:
        return OrderRejected(
            f"Binance rejected the cancel{tag}. The order may already be closed.",
            venue_code=None if code is None else str(code),
            retryable=False,
        )
    if code == -1121:
        return ConnectorConfigError(
            "Binance does not know that symbol (-1121). Use a symbol from instruments().",
            field="symbol",
            details={"venue_code": "-1121"},
        )
    return ConnectorConfigError(
        f"Binance refused the request (HTTP {status}{tag}). This is a request problem, not an "
        "outage: check the environment, symbol and options.",
        details={"venue_code": "" if code is None else str(code)},
    )
