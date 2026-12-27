"""The contract of the connector: `check_connector`, then the behaviours of Spec 33 section 9."""

from __future__ import annotations

import pytest
from vector_trading.extensions.testing import check_connector
from vth.community_equitysi.binance_demo import BinanceDemo, BinanceSandbox, connectors
from vth.community_equitysi.binance_demo._binance import testing


def test_the_package_gives_its_two_connectors() -> None:
    assert connectors() == [BinanceDemo, BinanceSandbox]


@pytest.mark.parametrize("connector", [BinanceDemo, BinanceSandbox])
def test_the_connector_meets_the_contract(connector: type) -> None:
    check_connector(connector)


class TestContractDemo(testing.ContractCase):
    """The core's contract suite on `binance-demo`, over the venue's stand-in."""

    connector_class = BinanceDemo


class TestContractTestnet(testing.ContractCase):
    """The core's contract suite on `binance-sandbox`, over the venue's stand-in."""

    connector_class = BinanceSandbox
