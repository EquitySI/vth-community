"""Venue error code to core error translation.

Rules:
- Raise only the core classes from ``vector_trading.connectors.errors``; the table is closed.
  An already-gone order (Binance -2011, OKX order-not-found) is ``UnknownOrderState``.
- Rate limits carry ``retry_after``; rejections carry ``venue_code`` and ``retryable``.
- A message never contains a field value, signature or token.
"""
