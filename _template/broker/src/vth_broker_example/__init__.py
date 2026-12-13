"""A broker connector for vth, written from the template (Spec 33, Spec 41 section 2.4).

`TemplateConnector` starts as the core's in-memory fake venue under your own id. It contacts no host
and keeps its account in memory, so every contract test passes from the first commit. To talk to a
real venue, change the base class to `vector_trading.extensions.contracts.Connector`, write each
`async` method against the venue, and keep `tests/test_package.py` green.

Rename: replace `example` by your name in `pyproject.toml`, in this file (the `id`) and in
`tests/test_package.py`, and rename this folder to `vth_broker_<your name>`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import ClassVar

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment

__all__ = ["TemplateConnector"]

__version__ = "0.1.0"

LIVE_HOST = "api.venue.invalid"


class TemplateConnector(FakeConnector):
    """The LIVE half of a fake venue, with its own id and host; replace it with your venue.

    A community connector serves one environment: LIVE, under the venue's own id. The core ships the
    sandbox halves, as `<venue>-sandbox` (Spec 34 section 12).
    """

    id = "example"  # lower-case letters, digits and hyphens
    name = "Example broker"
    version = "0.1.0"
    description = "The template of a broker connector: an in-memory venue that contacts no host."
    contract_revision = 2
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))
    #: The hosts the environment may reach, lower case. A base URL on any other host is refused.
    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {Environment.LIVE: (LIVE_HOST,)}
    base_urls: ClassVar[Mapping[Environment, str]] = {Environment.LIVE: f"https://{LIVE_HOST}"}
