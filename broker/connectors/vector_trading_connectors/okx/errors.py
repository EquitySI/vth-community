"""OKX v5 code -> core connector error translation.

The table is closed: only classes from ``vector_trading.connectors.errors`` are raised and none is
added here. A message names the venue code and the fix; it never contains the venue's own ``msg``
text, a key, a passphrase, a signature or a request value, so nothing from a request can reach an
error.

``context`` says what the failing request was doing, because the same HTTP status means different
things: a 5xx on a read is ``VENUE_UNAVAILABLE``, but on an order write the execution status is
unknown and it is ``ORDER_UNKNOWN``. OKX returns most business errors as HTTP 200 with a non-zero
``code`` (or a per-item ``sCode``), so the code is the primary signal and the status is the
fallback.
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
    "DEFAULT_RATE_LIMIT_SECONDS",
    "IP_ALLOWLIST_CODES",
    "Context",
    "is_duplicate_order",
    "map_error",
]

#: OKX rate-limit windows are two seconds; a 429 without ``Retry-After`` waits one window.
DEFAULT_RATE_LIMIT_SECONDS = 2.0

#: 50011 rate limit, 50013 busy, 50040 too frequent, 50061 order rate limit, liquidation throttles.
_RATE_LIMIT = frozenset({"50011", "50013", "50040", "50061", "51113", "51115"})

#: A client order id already used. 50071 is the generic "already exists" wording, checked for a
#: submit only; 51016 is the documented order-id code.
_DUPLICATE = frozenset({"51016", "50071"})

#: Timestamp / clock codes.
_CLOCK = frozenset({"50102", "50112"})

#: The API key belongs to the other environment (demo key on LIVE or live key on SANDBOX).
_WRONG_ENVIRONMENT = frozenset({"50101"})

#: Passphrase-specific refusal.
_PASSPHRASE = frozenset({"50105"})

#: IP allowlist refusal.
_IP_ALLOWLIST = frozenset({"50035", "50110", "50121"})
#: The same codes, public so ``doctor()`` can name the exact refusal.
IP_ALLOWLIST_CODES = _IP_ALLOWLIST

#: Key, signature and permission refusals (passphrase and IP handled first).
_AUTH = frozenset(
    {
        "50030",
        "50100",
        "50103",
        "50104",
        "50106",
        "50107",
        "50111",
        "50113",
        "50114",
        "50119",
        "50120",
        "50123",
    }
)

#: Cancel/query codes that mean "no such open order"; an already-gone order is ORDER_UNKNOWN.
_ORDER_GONE = frozenset({"51063", "51400", "51401", "51402", "51403", "51405", "51503", "51603"})

#: Account-level restrictions: the key works, but the venue will not trade this account.
_HALTED = frozenset({"50007", "50009", "50012", "50027", "50029", "51024"})

#: Codes that say an order write may or may not have reached the matching engine.
_UNKNOWN_EXECUTION = frozenset({"50004", "50026", "51054"})

#: The instrument cannot trade right now (not listed, suspended, blocked, questionnaire).
_INSTRUMENT_CLOSED = frozenset({"50033", "51021", "51022", "54101"})

#: Venue-side order constraints that the core model cannot see (minimum amount, lot, price band).
_ORDER_CONSTRAINT = frozenset(
    {"51000", "51004", "51006", "51009", "51101", "51116", "51120", "51121", "51020", "50122"}
)

#: Unknown instId / instrument type.
_SYMBOL = frozenset({"51001", "51015", "51026"})

#: A demo-only limitation, or a feature that demo trading refuses.
_DEMO_ONLY = frozenset({"50053"})
_DEMO_UNSUPPORTED = frozenset({"50038"})


class Context(StrEnum):
    """What the failing request was for."""

    READ = "read"
    AUTH = "auth"
    SUBMIT = "submit"
    CANCEL = "cancel"
    QUERY = "query"


def _write(context: Context) -> bool:
    return context in (Context.SUBMIT, Context.CANCEL)


def is_duplicate_order(code: str | None) -> bool:
    """Whether a submit's ``sCode``/``code`` says the ``clOrdId`` already exists."""
    return code is not None and str(code) in _DUPLICATE


def _auth_error(code: str) -> AuthFailed:
    details = {"venue_code": code}
    if code in _PASSPHRASE:
        return AuthFailed(
            "OKX rejected the passphrase (50105). Check the passphrase field of the API key; it "
            "is not the secret key. Recreate the key if the passphrase is lost.",
            details=details,
        )
    if code in _IP_ALLOWLIST:
        return AuthFailed(
            f"OKX rejected this machine's IP ({code}). Add the machine's public IP to the API "
            "key's IP allowlist in the OKX API management page, then authenticate again.",
            details=details,
        )
    if code in _WRONG_ENVIRONMENT:
        return AuthFailed(
            "OKX rejected the key for this environment (50101). A SANDBOX account needs a key "
            "created in Demo Trading; a LIVE account needs a live key.",
            details=details,
        )
    if code in {"50120", "50123"}:
        return AuthFailed(
            f"OKX reports the API key lacks permission ({code}). Enable Read, and Trade to place "
            "orders, on the key, then authenticate again.",
            details=details,
        )
    return AuthFailed(
        f"OKX rejected the API key or its signature ({code}). Check that api_key, api_secret and "
        "passphrase belong to the same key, that the key has Read permission, and that this "
        "machine's IP is allowlisted.",
        details=details,
    )


def map_error(
    status: int,
    code: str | None,
    message: str | None,
    retry_after: float | None,
    context: Context,
) -> ConnectorError:
    """Translate one OKX failure into a core error.

    ``status`` is the HTTP status, ``code`` is the top-level ``code`` or the order ``sCode``,
    ``message`` is the venue's own text (never copied into the result) and ``retry_after`` comes
    from the ``Retry-After`` header.
    """
    del message  # the venue's text can echo a request value; it is never copied
    tag = f" ({code})" if code else f" (HTTP {status})"
    wait = retry_after if retry_after is not None and retry_after > 0 else None

    if status == 429 or (code is not None and code in _RATE_LIMIT):
        return RateLimited(
            f"OKX rate limited the request{tag}. Wait {wait or DEFAULT_RATE_LIMIT_SECONDS:g} "
            "seconds before the next request.",
            retry_after=wait or DEFAULT_RATE_LIMIT_SECONDS,
        )
    if code is not None and code in _CLOCK:
        return ConnectorConfigError(
            f"OKX rejected the request timestamp{tag}: this machine's clock differs from OKX's, "
            "or the timestamp header was malformed. Sync the system clock (NTP) and retry; the "
            "connector corrects for a measured offset but the offset is stale.",
            details={"venue_code": code},
        )
    if code is not None and (
        code in _PASSPHRASE or code in _IP_ALLOWLIST or code in _WRONG_ENVIRONMENT
    ):
        return _auth_error(code)
    if code is not None and code in _AUTH:
        return _auth_error(code)
    if code is not None and code in _ORDER_GONE and context in (Context.CANCEL, Context.QUERY):
        return UnknownOrderState(
            f"OKX has no open order with that id{tag}: it is filled, canceled, expired or never "
            "reached the venue. Reconcile with open_orders and fills_since."
        )
    if status >= 500 or (code is not None and code in _UNKNOWN_EXECUTION):
        if _write(context):
            return UnknownOrderState(
                f"OKX did not confirm the order request{tag}; it may have executed. Do not "
                "resend with a new id: reconcile with open_orders and fills_since."
            )
        return VenueUnavailable(f"OKX is unavailable{tag}. Retry later.", retry_after=wait)
    if status == 403 and code is None:
        return VenueUnavailable(
            "OKX blocked the request at its gateway (HTTP 403). Slow down and retry later.",
            retry_after=wait or DEFAULT_RATE_LIMIT_SECONDS,
        )
    if code is not None and code in _HALTED:
        return AccountHalted(
            f"OKX reports the account cannot trade{tag}. Check the account status and message "
            "from OKX support; no order was placed.",
            reason="venue_trading_restricted",
        )
    if context is Context.SUBMIT:
        if code is not None and code.startswith("51008"):
            return OrderRejected(
                f"OKX rejected the order: insufficient balance{tag}. Transfer or deposit the "
                "quote currency, then submit again.",
                venue_code=code,
                retryable=False,
            )
        if code is not None and code in _INSTRUMENT_CLOSED:
            return OrderRejected(
                f"OKX rejected the order because the instrument is not open for trading{tag}. "
                "Choose a live instrument from instruments().",
                venue_code=code,
                retryable=False,
            )
        if code is not None and code in _ORDER_CONSTRAINT:
            return OrderRejected(
                f"OKX rejected the order because it violates a venue order rule{tag}. Check sz, "
                "px and the instrument's minSz/lotSz/tickSz; OKX publishes no minimum notional, "
                "so that check is venue-side.",
                venue_code=code,
                retryable=False,
            )
        return OrderRejected(
            f"OKX rejected the order{tag}. See details.venue_code; fix the order and use a new "
            "client_order_id.",
            venue_code=code,
            retryable=False,
        )
    if context is Context.CANCEL:
        return OrderRejected(
            f"OKX rejected the cancel{tag}. The order may already be closed.",
            venue_code=code,
            retryable=False,
        )
    if code is not None and code in _SYMBOL:
        return ConnectorConfigError(
            f"OKX does not know that instrument{tag}. Use a symbol from instruments().",
            field="symbol",
            details={"venue_code": code},
        )
    if code is not None and code in _DEMO_UNSUPPORTED:
        return ConnectorConfigError(
            f"this OKX feature is unavailable in demo trading{tag}. Use a LIVE account for it.",
            details={"venue_code": code},
        )
    if code is not None and code in _DEMO_ONLY:
        return ConnectorConfigError(
            f"this OKX feature is only available in demo trading{tag}. Use a SANDBOX account.",
            details={"venue_code": code},
        )
    if status == 404:
        return ConnectorConfigError(
            "OKX answered HTTP 404 for this endpoint. Check the base_url and the connector "
            "version.",
            details={"venue_code": "" if code is None else code},
        )
    return ConnectorConfigError(
        f"OKX refused the request{tag}. This is a request problem, not an outage: check the "
        "environment, instrument and options.",
        details={"venue_code": "" if code is None else code},
    )
