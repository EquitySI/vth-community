"""Parsing of venue payloads into the core models.

Rules:
- Import the models from ``vector_trading.connectors.models``; never copy them.
- Parse numbers from the venue's strings into ``Decimal``. No ``float``, no pandas, no numpy.
- Every venue status word maps into the eight ``OrderStatus`` values; an unknown word stays
  ``UNKNOWN`` and is never turned into FILLED or CANCELED.
- Datetimes are UTC.
"""
