"""SSI FastConnect venue: RSA-signed cash trading on HOSE, HNX and UPCOM.

``CONNECTOR`` is the single export the package's ``connectors()`` entry point looks for; importing
this module imports no other venue and reads no credential.
"""

from __future__ import annotations

from .client import SsiConnector

__all__ = ["CONNECTOR", "SsiConnector"]

CONNECTOR = SsiConnector
