"""The declarative surface of the SSI connector: credential fields, auth steps and capabilities.

Spec 33 D4: a connector declares the inputs, never the rendering. These descriptors are the only
thing a CLI, API, web or mobile client reads before authentication.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Capabilities,
    Environment,
    FieldKind,
    FieldSpec,
    OrderType,
    TimeInForce,
)

__all__ = [
    "CAPABILITIES",
    "CHALLENGE_STEP",
    "CHALLENGE_TTL",
    "COMPLETE_STEP",
    "CREDENTIALS_STEP",
    "CREDENTIAL_FIELDS",
    "METHODS",
    "OTP_METHODS",
]

#: The authentication methods SSI registers per account; ``twoFactorType`` maps them to 0/1.
METHODS: Final = ("PIN", "SMS OTP", "Email OTP", "Smart OTP")
#: The methods whose code is requested with ``GetOTP``.
OTP_METHODS: Final = frozenset({"SMS OTP", "Email OTP"})
#: An authentication-code entry is short-lived; the caller starts over after this.
CHALLENGE_TTL: Final = timedelta(minutes=5)

CREDENTIAL_FIELDS: Final = (
    FieldSpec(
        name="consumer_id",
        label="ConsumerID",
        kind=FieldKind.TEXT,
        required=True,
        help="The ConsumerID of the SSI iBoard API connection key.",
    ),
    FieldSpec(
        name="consumer_secret",
        label="ConsumerSecret",
        kind=FieldKind.SECRET,
        required=True,
        help="The ConsumerSecret shown once when the key was created.",
    ),
    FieldSpec(
        name="private_key",
        label="PrivateKey (base64 XML RSAKeyValue)",
        kind=FieldKind.SECRET,
        required=True,
        help=(
            "The PrivateKey from the same key file. SSI issues a base64 XML RSAKeyValue document; "
            "paste it whole, newlines allowed."
        ),
    ),
)

CREDENTIALS_STEP: Final = AuthStep(
    id="credentials",
    kind=AuthKind.CREDENTIALS,
    title="SSI connection keys",
    description=(
        "Paste the three values of the iBoard API connection key. The ConsumerID and secret are "
        "checked with a read-token request; the private key is parsed and used to sign orders."
    ),
    fields=CREDENTIAL_FIELDS,
)

CHALLENGE_STEP: Final = AuthStep(
    id="challenge",
    kind=AuthKind.CHALLENGE,
    title="SSI second factor",
    description=(
        "Choose the method registered for this SSI account. PIN and Smart OTP need the code now. "
        "SMS OTP and Email OTP: send the method alone first and SSI sends an OTP, then send the "
        "method and the code."
    ),
    fields=(
        FieldSpec(
            name="method",
            label="Authentication method",
            kind=FieldKind.SELECT,
            required=True,
            options=METHODS,
            help="SSI's twoFactorType is 0 for PIN and 1 for every OTP method.",
        ),
        FieldSpec(
            name="code",
            label="PIN or one-time code",
            kind=FieldKind.OTP,
            required=False,
            help=(
                "Required for PIN and Smart OTP. Omit it on the first SMS/Email call to request "
                "an OTP. SSI saves the code when it accepts it."
            ),
        ),
    ),
)

COMPLETE_STEP: Final = AuthStep(
    id="complete",
    kind=AuthKind.COMPLETE,
    title="Access token issued",
    description="SSI issued the 8-hour access token; the account is ready for trading calls.",
)

CAPABILITIES: Final = Capabilities(
    markets=("hose", "hnx", "upcom"),
    order_types=(OrderType.LIMIT,),
    tifs=(TimeInForce.DAY,),
    environments=(Environment.LIVE,),
    supports_cancel=True,
    supports_partial_fill=True,
    supports_stream=False,
    instrument_source="static",
    notes=(
        "LIVE only: SSI publishes no public test host for FastConnect Trading. LIMIT/DAY only: "
        "the cash API order types are the session-bound LO/ATO/ATC/MP/MTL/MOK/MAK/PLO, of which "
        "only LO is a plain limit order and it carries no time in force. Symbols come from the "
        "'symbols' option (SYMBOL:exchange) because the Trading API has no symbol list. The "
        "exchange's daily price band (+/-7% HOSE, 10% HNX, 15% UPCOM) is enforced by the venue and "
        "cannot be expressed in Constraints; the connector reports the finest exchange tick and "
        "enforces HOSE's tiered tick (10/50/100) before sending. SSI does not return requestID in "
        "its order book, so identical orders are reported UNKNOWN and cancelled only by venue "
        "order id. Options: account_no (required), symbols, device_id, two_factor_type."
    ),
)
