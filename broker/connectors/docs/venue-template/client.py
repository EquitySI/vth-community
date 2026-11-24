"""The Connector subclass and its signed HTTP calls.

Copy this file, rename ``ExampleConnector`` and fill in the venue calls.

Rules:
- Subclass ``vector_trading.connectors.base.Connector``; declare ``id``, ``name``, ``version``,
  ``description``, ``fields``, ``auth_steps`` (first is CREDENTIALS), ``capabilities``, ``hosts``,
  ``sandbox_headers`` and ``base_urls``.
- ``hosts`` lists the hostname of every environment. A demo that runs on the production host lists
  the same hostname under both ``LIVE`` and ``SANDBOX`` and declares the marker in
  ``sandbox_headers`` (Spec 33 C13). A distinct sandbox host declares ``sandbox_headers = {}``.
  A venue with no test host declares only ``LIVE`` and refuses a ``SANDBOX`` config.
- ``base_urls`` supplies the default URL per environment. A config ``base_url`` may override it,
  but its host must be in ``hosts[environment]`` or the constructor refuses it.
- Every request — auth, instruments, account, submit, cancel, open orders, fills — builds its
  headers with ``self.request_headers(extra)``. The base method merges ``extra`` and writes the
  sandbox markers last; never assemble a header dict by hand and never override the method.
- ``httpx.AsyncClient`` only. Accept an injected client or transport so tests use
  ``httpx.MockTransport``.
- Read secrets from ``ConnectorConfig.fields``; never print, log, return or raise them.
- Money and quantities are ``Decimal``; never ``float``.
- Map, sign and translate. Do not decide whether an order is allowed (core owns that).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar

from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import Environment

__all__ = ["ExampleConnector"]


class ExampleConnector(Connector):
    """One venue account. Replace every value below with the venue's own."""

    id = "example"
    name = "Example"
    version = "0.1.0"
    description = "One line that names the market, the environment and the order types."

    #: Hostnames per environment, lower case and without a scheme (Spec 33 C9/C13).
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.LIVE: ("api.example.invalid",),
        # A demo on the production host repeats the LIVE entry here:
        # Environment.SANDBOX: ("api.example.invalid",),
        Environment.SANDBOX: ("sandbox.example.invalid",),
    }

    #: Markers that make a SANDBOX request distinct on a shared host (OKX: one header).
    #: Keep this empty when the sandbox host is distinct from every LIVE host.
    sandbox_headers: ClassVar[Mapping[str, str]] = {}

    #: Default URL per environment; the config's ``base_url`` overrides it.
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.LIVE: "https://api.example.invalid",
        Environment.SANDBOX: "https://sandbox.example.invalid",
    }

    # fields: ClassVar[tuple[FieldSpec, ...]] = (...)
    # auth_steps: ClassVar[tuple[AuthStep, ...]] = (credentials_step, ...)
    # capabilities: ClassVar[Capabilities] = Capabilities(...)

    # Every call is built like this; the marker headers come from the base method:
    #
    #     response = await http.get(
    #         f"{self.resolve_base_url(self.environment)}/v1/instruments",
    #         headers=self.request_headers({"X-API-Key": key}),
    #     )
    #
    # Implement connect, auth, refresh, instruments, constraints, account, submit, cancel,
    # open_orders, fills_since and doctor against that URL and those headers.
