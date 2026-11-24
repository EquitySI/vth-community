"""Venue template. Copy this directory to ``vector_trading_connectors/<venue>/``.

Export the connector class as ``CONNECTOR``. ``vector_trading_connectors.connectors()`` finds it;
do not add an entry point and do not edit ``pyproject.toml``. Import nothing from another venue.

``client.py`` declares ``hosts``, ``sandbox_headers`` and ``base_urls`` (Spec 33 C13). Every
request header is built with ``self.request_headers(extra)``; do not override that method and do
not keep a second header builder.
"""

# from .client import ExampleConnector
#
# CONNECTOR = ExampleConnector
