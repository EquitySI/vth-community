"""`equitysi-demo-connector`: a demo broker connector (Spec 33, Spec 41 section 2.4).

`VenueConnector` is the core's in-memory fake venue under its own id: the account, its orders and
its fills live in memory, an order fills at the price it is given, and no order leaves the
machine. It contacts no host: `broker.demo.invalid` is a reserved name that never resolves. It
shows the shape of a connector entry; `_template/connector` is the start of a real one.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import ClassVar

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment

__all__ = ["VenueConnector"]

LIVE_HOST = "broker.demo.invalid"


class VenueConnector(FakeConnector):
    """The LIVE half of a fake venue, with its own id and a host that never resolves.

    A community connector serves one environment: LIVE, under the venue's own id. The core ships
    the sandbox halves, as `<venue>-sandbox` (Spec 34 section 12).
    """

    id = "equitysi-demo-connector"  # lower-case letters, digits and hyphens
    name = "Demo connector"
    version = "0.1.0"
    description = "An in-memory venue that contacts no host and places no real order: a demo."
    contract_revision = 2
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))
    #: The hosts the environment may reach, lower case. A base URL on any other host is refused.
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {Environment.LIVE: (LIVE_HOST,)}
    base_urls: ClassVar[Mapping[Environment, str]] = {Environment.LIVE: f"https://{LIVE_HOST}"}
