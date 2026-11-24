"""The Connector subclass and its signed HTTP calls.

Rules:
- Subclass ``vector_trading.connectors.base.Connector``; declare ``id``, ``name``, ``version``,
  ``description``, ``fields``, ``auth_steps`` (first is CREDENTIALS), ``capabilities`` and
  ``production_hosts``. List SANDBOX in ``capabilities.environments`` when a test host exists.
- ``httpx.AsyncClient`` only. Accept a transport so tests inject ``httpx.MockTransport``.
- Read secrets from ``ConnectorConfig.fields``; never print, log, return or raise them.
- Money and quantities are ``Decimal``; never ``float``.
- Map, sign and translate. Do not decide whether an order is allowed (core owns that).
"""
