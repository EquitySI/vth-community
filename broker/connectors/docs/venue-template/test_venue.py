"""Venue tests (rename to ``test_<venue>.py``), plus ``testing.py`` for the contract case.

Rules:
- Replay ``fixtures/`` through ``httpx.MockTransport``; never call a live host.
- A test that calls the venue's sandbox by hand is marked ``@pytest.mark.network``.
- ``testing.py`` defines ``ContractCase(ConnectorContract)``: ``credentials()``, ``bad_credentials()``
  and ``answers()`` (every value contains ``ConnectorContract.secret_marker``), the ``config``,
  ``connector`` and ``transport`` fixtures. ``tests/test_contract.py`` runs it for the venue.
- Include a redaction test: the marker appears in no ``str``, ``repr``, error, log line or model.
- Fixtures are sanitized: no key, secret, token, signature, account number.
"""
