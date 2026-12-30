"""The SSI FastConnect cash trading connector: the auth plan, order entry and reconciliation.

One account talks to SSI's LIVE cash host; SSI publishes no public test host, so the connector
declares ``LIVE`` only. Queries use the read token. Placing and cancelling an order signs the exact
JSON body with the RSA key and uses the token obtained with the authentication code. SSI can keep
that code, so ``refresh()`` renews the 8-hour token without a human and raises ``AuthRequired``
with the challenge when it cannot (Spec 33, C8).

The venue decides whether an order is allowed; this class maps, signs and translates. See
``NOTES.md`` for the pinned specification, the endpoint and field map, and every documented delta.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import ClassVar

import httpx
from vector_trading.connectors.base import Connector
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    AccountSnapshot,
    AuthStep,
    Capabilities,
    Check,
    ConnectorConfig,
    Constraints,
    Environment,
    FieldKind,
    FieldSpec,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
)

from .descriptors import (
    CAPABILITIES,
    CHALLENGE_STEP,
    CHALLENGE_TTL,
    COMPLETE_STEP,
    CREDENTIAL_FIELDS,
    CREDENTIALS_AGAIN,
    CREDENTIALS_STEP,
    MISSING_FIELDS,
    OTP_METHODS,
)
from .models import (
    SymbolsError,
    instrument,
    number,
    parse_account_number,
    parse_positions,
    parse_symbols,
)
from .orders import SsiOrders
from .signing import PrivateKey
from .transport import (
    CASH_BALANCE,
    STOCK_POSITION,
    SsiTransport,
)

__all__ = ["SsiConnector"]

logger = logging.getLogger(__name__)


def _two_factor(method: str) -> str:
    """SSI's ``twoFactorType``: 0 is PIN, 1 is every OTP method."""
    return "0" if method == "PIN" else "1"


def _iso_z(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SsiConnector(Connector):
    """One SSI cash trading account over the FastConnect Trading REST API."""

    id = "ssi"
    name = "SSI FastConnect"
    version = "1.0.0"
    description = (
        "SSI FastConnect cash trading (HOSE, HNX, UPCOM) over RSA-signed REST calls: the "
        "second-factor 8-hour access token, limit orders, cancels, balances and positions in VND."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        CREDENTIALS_STEP,
        CHALLENGE_STEP,
        COMPLETE_STEP,
    )
    capabilities: ClassVar[Capabilities] = CAPABILITIES
    #: Revision 2: keyed by (id, environment); a SANDBOX account gets the named fence error.
    contract_revision: ClassVar[int] = 2
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.LIVE: ("fc-tradeapi.ssi.com.vn",)
    }
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.LIVE: "https://fc-tradeapi.ssi.com.vn"
    }

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http=http, clock=clock)
        resolved = self.resolve_base_url(config.environment)
        if resolved is None:
            raise ConnectorConfigError(
                f"connector '{self.id}' has no base URL for {config.environment.value}. "
                "Set base_url or use the LIVE environment.",
                field="base_url",
            )
        self._account_no = self._read_account_no(config.fields)
        self._instruments = self._read_instruments(config.fields)
        self._device_id = config.options.get("device_id", "vector-trading").strip()
        if not self._device_id:
            raise ConnectorConfigError(
                "option 'device_id' must be a non-empty device identifier. "
                "SSI requires it on every order (a MAC address or a stable app id).",
                field="device_id",
            )
        self._two_factor_type = config.options.get("two_factor_type", "1").strip()
        if self._two_factor_type not in {"0", "1"}:
            raise ConnectorConfigError(
                "option 'two_factor_type' must be 0 (PIN) or 1 (OTP).",
                field="two_factor_type",
            )
        self._connection: dict[str, str] = {}
        self._key_cache: PrivateKey | None = None
        self._transport = SsiTransport(
            base_url=resolved,
            account_no=lambda: self._account_no,
            consumer_id=lambda: self._field("consumer_id"),
            consumer_secret=lambda: self._field("consumer_secret"),
            key=self._key,
            clock=self.now,
            http=http,
            request_headers=self.request_headers,
        )
        self._orders = self._new_orders()

    def _new_orders(self) -> SsiOrders:
        """The ledger of the orders of one account number, empty."""
        return SsiOrders(
            transport=self._transport,
            account_no=self._require_account,
            device_id=self._device_id,
            token=self._token,
            clock=self.now,
            instrument_of=self._instrument,
        )

    # ------------------------------------------------------------------ fields, then options

    def _read_account_no(self, fields: Mapping[str, str]) -> str:
        """The account number: the field first, then the option; empty when neither is set."""
        typed = fields.get("account_no")
        if not typed:
            return self.config.options.get("account_no", "").strip()
        try:
            return parse_account_number(typed)
        except ValueError as exc:
            raise ConnectorConfigError(
                f"field 'account_no' is not valid: {exc}. "
                "Type the number of your SSI cash trading account.",
                field="account_no",
            ) from None

    def _read_instruments(self, fields: Mapping[str, str]) -> dict[str, Instrument]:
        """The instruments of the symbols, in their order: the field first, then the option."""
        typed = fields.get("symbols")
        try:
            listed = parse_symbols(typed or self.config.options.get("symbols", ""))
        except SymbolsError as exc:
            # A field may hold anything a person pasted, so its message repeats no value.
            wrong = (
                f"field 'symbols' is malformed at entry {exc.entry}. Name each stock once, with "
                "hose, hnx or upcom:"
                if typed
                else f"option 'symbols' is malformed: {exc}. Use"
            )
            raise ConnectorConfigError(
                f"{wrong} SSI:hose,PVS:hnx,ACB:upcom.", field="symbols"
            ) from None
        return {symbol: instrument(symbol, exchange) for symbol, exchange in listed}

    def _missing(self) -> bool:
        """Whether no account number is known. A caller that sets ``options`` is never asked for a
        field: its reads and orders say that the number is missing, as they always did."""
        return not self._account_no and not self.config.options

    def _from_before(self) -> bool:
        """Whether the account was stored before its number was a field: only the keys are there."""
        return self._missing() and bool(self.config.fields.get("consumer_id"))

    def next_step(self) -> AuthStep | None:
        """The pending step. ``account_no`` is required in the first one only when it is missing. An
        account from before gets there without it, and ``auth`` then asks for it."""
        step = super().next_step()
        if step is None or step.id != CREDENTIALS_STEP.id:
            return step
        if self._missing() and not self._from_before():
            return step
        return replace(
            step,
            fields=tuple(
                replace(spec, required=False) if spec.name == "account_no" else spec
                for spec in step.fields
            ),
        )

    def _require_account(self) -> str:
        if not self._account_no:
            raise ConnectorConfigError(
                "field 'account_no' is not set. Sign in again and type the number of your SSI "
                "cash trading account; every query and order needs it.",
                field="account_no",
            )
        return self._account_no

    def _field(self, name: str) -> str:
        value = self._connection.get(name) or self.config.fields.get(name, "")
        if not value:
            raise ConnectorConfigError(
                f"field '{name}' is not set. Complete the credentials step in the SSI account.",
                field=name,
            )
        return value

    def _key(self) -> PrivateKey:
        if self._key_cache is None:
            self._key_cache = PrivateKey.from_ssi(self._field("private_key"))
        return self._key_cache

    # ------------------------------------------------------------------ lifecycle

    async def connect(self) -> None:
        """Take the HTTP client that the core passed; idempotent, and it makes no venue call."""
        if self.connected:
            return
        await self._transport.open()
        self._mark_connected()

    async def close(self) -> None:
        """Drop every token; idempotent. The core closes the HTTP client that it passed."""
        if not self.connected:
            return
        await self._transport.close()
        self._mark_disconnected()

    # ------------------------------------------------------------------ auth

    def _validate(self, step: AuthStep, inputs: Mapping[str, str]) -> dict[str, str]:
        known = {spec.name for spec in step.fields}
        for key in sorted(inputs):
            if key not in known:
                raise ConnectorConfigError(
                    f"auth step '{step.id}' has no field '{key}'. "
                    f"Send only: {', '.join(sorted(known)) or 'nothing'}.",
                    field=key,
                )
        values: dict[str, str] = {}
        for spec in step.fields:
            raw = inputs.get(spec.name)
            if raw is not None and not isinstance(raw, str):
                raise ConnectorConfigError(
                    f"field '{spec.name}' of step '{step.id}' must be a string.",
                    field=spec.name,
                )
            if not raw:
                if spec.required:
                    raise ConnectorConfigError(
                        f"auth step '{step.id}' needs the field '{spec.name}'. "
                        "Provide it from a fields file or stdin.",
                        field=spec.name,
                    )
                continue
            if spec.kind is FieldKind.SELECT and raw not in spec.options:
                raise ConnectorConfigError(
                    f"field '{spec.name}' must be one of {', '.join(spec.options)}.",
                    field=spec.name,
                )
            values[spec.name] = raw
        return values

    def _challenge(self, hint: str | None) -> AuthStep:
        return replace(CHALLENGE_STEP, expires_at=self.now() + CHALLENGE_TTL, hint=hint)

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        """Advance credentials -> challenge -> complete; the token pair is the session."""
        self.require_connected()
        if self._authenticated:
            return None
        step = self.next_step()
        if step is None:
            return None
        values = self._validate(step, inputs)
        if step.id == CREDENTIALS_STEP.id:
            account_no, instruments = self._account_no, self._instruments
            if "account_no" in values:
                account_no = self._read_account_no(values)
            if "symbols" in values:
                instruments = self._read_instruments(values)
            if not account_no and self._missing():
                # The core stores what this step was given: a new key must be checked by SSI first.
                if self._from_before() and values.items() <= self.config.fields.items():
                    return CREDENTIALS_AGAIN
                raise ConnectorConfigError(
                    f"auth step '{step.id}' needs the field 'account_no': the number of your SSI "
                    "cash trading account.",
                    field="account_no",
                )
            self._connection = dict(values)
            self._key_cache = None
            self._key()
            await self._transport.request_read_token(self._two_factor_type)
            # Only now: a sign-in that failed leaves the account that is read as it was.
            if account_no != self._account_no:
                self._account_no, self._orders = account_no, self._new_orders()
            self._instruments = instruments
            challenge = self._challenge(
                hint="SSI accepted the connection keys. Choose the registered method next."
            )
            self.set_pending(challenge)
            return challenge
        if step.id == CHALLENGE_STEP.id:
            if self._missing():
                self.reset_pending()
                raise ChallengeExpired(MISSING_FIELDS)
            if step.expires_at is not None and self.now() > step.expires_at:
                self.reset_pending()
                raise ChallengeExpired(
                    f"the SSI authentication code for account '{self.id}:{self.config.account}' "
                    "expired. Start the authentication step again."
                )
            method = values["method"]
            code = values.get("code", "")
            if not code:
                if method in OTP_METHODS:
                    await self._transport.get_otp()
                    renewed = self._challenge(
                        hint=(
                            f"SSI sent a one-time code by {method}. Send 'method' and 'code' now; "
                            "the step expires in five minutes."
                        )
                    )
                    self.set_pending(renewed)
                    return renewed
                raise ConnectorConfigError(
                    f"field 'code' of step '{step.id}' is required for {method}.", field="code"
                )
            two_factor = _two_factor(method)
            await self._transport.request_trade_token(code=code, two_factor=two_factor)
            await self._transport.request_read_token(two_factor)
            self._two_factor_type = two_factor
            self._mark_authenticated()
            logger.info("account %s authenticated", self.config.account)
            return None
        return None

    async def _token(self, kind: str) -> str:
        if self._transport.expired(kind):
            await self.refresh()
        token = self._transport.token(kind)
        if token is None:
            raise AuthRequired(
                self._challenge(hint="The SSI token is missing; authenticate again.")
            )
        return token

    async def refresh(self) -> bool:
        """Renew both 8-hour tokens without a human when SSI kept the authentication code.

        When the venue refuses a no-code renewal the pending step becomes the challenge and
        ``AuthRequired`` carries it: an OTP or PIN is never replayed silently (Spec 33, C8).
        """
        self.require_connected()
        if self._from_before():
            raise AuthRequired(CREDENTIALS_AGAIN, message=MISSING_FIELDS)
        if self._authenticated and self._transport.fresh():
            return True
        try:
            await self._transport.renew(self._two_factor_type)
        except AuthFailed:
            self._transport.forget_saved_code()
            step = self._challenge(
                hint=(
                    "SSI did not renew the token without an authentication code. "
                    "Complete the second factor again so SSI can save it."
                )
            )
            self.set_pending(step)
            raise AuthRequired(step) from None
        self._mark_authenticated()
        logger.info("account %s refreshed the SSI token pair", self.config.account)
        return True

    # ------------------------------------------------------------------ instruments

    async def instruments(self) -> list[Instrument]:
        """The configured symbols, with each exchange's rules."""
        self.require_connected()
        if self._from_before():
            raise AuthRequired(CREDENTIALS_AGAIN, message=MISSING_FIELDS)
        return list(self._instruments.values())

    async def constraints(self, symbol: str) -> Constraints:
        """The normalized constraints of one configured symbol."""
        self.require_connected()
        return Constraints.from_instrument(self._instrument(symbol))

    def _instrument(self, symbol: str) -> Instrument:
        found = self._instruments.get(symbol.strip().upper())
        if found is None:
            raise ConnectorConfigError(
                f"symbol '{symbol}' is not configured for connector '{self.id}'. "
                "Sign in again with it in the field 'symbols', as SYMBOL:exchange.",
                field="symbol",
            )
        return found

    # ------------------------------------------------------------------ account

    async def account(self) -> AccountSnapshot:
        """Cash, equity, buying power and settled stock positions, all in VND."""
        self.require_authenticated()
        account_no = self._require_account()
        balance = await self._transport.send(
            "GET",
            CASH_BALANCE,
            context="query",
            params={"account": account_no},
            token=await self._token("read"),
        )
        data = self._transport.data(balance)
        try:
            cash = number(data.get("cashBal"), "cashBal")
            equity = number(
                data.get("totalAssets", data.get("totalAsset", data.get("totalasset"))),
                "totalAssets",
            )
            buying_power = number(data.get("purchasingPower"), "purchasingPower")
        except ValueError as exc:
            raise VenueUnavailable(
                f"SSI returned an unreadable balance ({exc}). Retry later."
            ) from None
        raw_positions = await self._transport.send(
            "GET",
            STOCK_POSITION,
            context="query",
            params={"account": account_no},
            token=await self._token("read"),
        )
        try:
            positions = parse_positions(self._transport.data(raw_positions).get("stockPositions"))
        except ValueError as exc:
            raise VenueUnavailable(
                f"SSI returned unreadable positions ({exc}). Retry later."
            ) from None
        return AccountSnapshot(
            account_id=f"{self.id}:{self.config.account}",
            environment=self.config.environment,
            currency="VND",
            cash=cash,
            equity=equity,
            buying_power=buying_power,
            positions=positions,
            at=self.now(),
        )

    # ------------------------------------------------------------------ orders

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Sign and place a limit order; the ack's venue id appears after the next poll."""
        self.require_authenticated()
        return await self._orders.submit(order)

    async def cancel(self, client_order_id: str) -> None:
        """Sign and send a cancel for the venue order id bound to this client id."""
        self.require_authenticated()
        await self._orders.cancel(client_order_id)

    async def open_orders(self) -> list[OrderState]:
        """Orders still open at SSI, ordered by update time then venue order id."""
        self.require_authenticated()
        return await self._orders.open_orders()

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills derived from the order book's cumulative fills; cursor ``ssi:<count>``."""
        self.require_authenticated()
        return await self._orders.fills_since(cursor)

    # ------------------------------------------------------------------ doctor

    def _check_key(self) -> tuple[bool, str, str]:
        try:
            key = self._key()
        except ConnectorConfigError as exc:
            return (False, "the private key is missing or malformed", f"{exc}")
        probe = b"vector-trading:ssi/key-pair-probe"
        if key.verify(probe, key.sign(probe)):
            return (True, "the private key parses and its signature verifies", "")
        return (
            False,
            "the private key does not sign for its own modulus",
            "Re-paste the SSI key file.",
        )

    async def _probe_credentials(self) -> tuple[bool, str]:
        try:
            await self._transport.request_read_token(self._two_factor_type)
        except ConnectorError as exc:
            return (False, exc.code)
        return (True, "the ConsumerID and secret are accepted")

    async def doctor(self) -> list[Check]:
        """Key pair, token expiry, account, permissions and SSI's saved-code state."""
        self.require_connected()
        checks: list[Check] = []
        key_ok, key_detail, key_fix = self._check_key()
        if key_ok and self._authenticated:
            credentials_ok, credentials_detail = True, "the connection keys and token are accepted"
        elif key_ok:
            credentials_ok, credentials_detail = await self._probe_credentials()
        else:
            credentials_ok, credentials_detail = False, key_detail
        checks.append(
            Check(
                "credentials",
                key_ok and credentials_ok,
                f"{key_detail}; {credentials_detail}",
                "" if key_ok else key_fix,
            )
        )
        account_ok = bool(self._account_no)
        checks.append(
            Check(
                "account",
                account_ok,
                "the account number is set"
                if account_ok
                else "the account number is not set; SSI needs it for every read and order",
                ""
                if account_ok
                else "Sign in again and type the account number of your SSI cash trading account.",
            )
        )
        if not self._authenticated:
            checks.append(
                Check(
                    "permissions",
                    False,
                    "not authenticated",
                    "Complete the credentials and challenge steps, then run doctor again.",
                )
            )
        else:
            try:
                await self._transport.send(
                    "GET",
                    CASH_BALANCE,
                    context="query",
                    params={"account": self._require_account()},
                    token=await self._token("read"),
                )
                permissions = Check("permissions", True, "the account answers a balance query")
            except ConnectorError as exc:
                permissions = Check(
                    "permissions", False, exc.code, "Fix the account or its trading permission."
                )
            checks.append(permissions)
        expires = self._transport.expires_at("trade")
        valid = expires is not None and not self._transport.expired("trade")
        checks.append(
            Check(
                "session",
                valid,
                f"the trading token expires at {_iso_z(expires)}"
                if expires is not None
                else "no SSI access token yet",
                "" if valid else "Run the challenge step or refresh() to renew the token.",
            )
        )
        checks.append(
            Check(
                "auth_code_saved",
                self._transport.saved_code,
                "SSI saved the authentication code; refresh needs no human"
                if self._transport.saved_code
                else "no saved authentication code: refresh asks for the second factor",
                ""
                if self._transport.saved_code
                else "Authenticate with isSave so SSI can keep the code for 8-hour renewals.",
            )
        )
        checks.append(
            Check(
                "clock_skew",
                True,
                "SSI exposes no server-clock endpoint, so skew is not measurable; the venue "
                "token expiry is "
                + (_iso_z(expires) if expires is not None else "unknown")
                + " and the local clock is "
                + _iso_z(self.now())
                + ". A wrong clock shows up as an authentication or expiry failure.",
            )
        )
        checks.append(
            Check(
                "ip_allowlist",
                credentials_ok,
                "SSI applies the API IP allowlist server-side; an accepted authentication from "
                "this address proves it is allowed."
                if credentials_ok
                else "no accepted authentication, so the allowlist was not exercised; a "
                "blocked address fails authentication.",
                ""
                if credentials_ok
                else "Fix the credentials first; then retry from this address.",
            )
        )
        return checks
