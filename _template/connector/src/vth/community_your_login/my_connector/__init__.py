"""`your-login-my-connector`: a broker connector (Spec 33, Spec 41 section 2.4).

`VenueConnector` starts as the core's in-memory fake venue under its own id. It contacts no host
and keeps its account in memory, so every contract test passes from the first commit. To talk to
a real venue, change the base class to `vector_trading.extensions.contracts.Connector`, write
each `async` method against the venue through the core's `Http`, and keep the tests green.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import ClassVar

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment

__all__ = ["VenueConnector"]

LIVE_HOST = "api.broker.example"


class VenueConnector(FakeConnector):
    """The LIVE half of a fake venue, with its own id and host; replace it with your venue.

    A community connector serves one environment: LIVE, under the venue's own id. The core ships
    the sandbox halves, as `<venue>-sandbox` (Spec 34 section 12).
    """

    id = "your-login-my-connector"  # lower-case letters, digits and hyphens
    name = "My connector"
    #: The version of the connector in the core's contract, not the plugin's (pyproject.toml).
    version = "0.1.0"
    description = "An in-memory venue that contacts no host: the start of a broker connector."
    contract_revision = 2
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))
    #: The hosts the environment may reach, lower case. A base URL on any other host is refused.
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {Environment.LIVE: (LIVE_HOST,)}
    base_urls: ClassVar[Mapping[Environment, str]] = {Environment.LIVE: f"https://{LIVE_HOST}"}
