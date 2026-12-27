"""What the tests of the venue connectors share: the venues' order desks, the walk that records
every request, the rules SPL-R1 to SPL-R8, the sandbox proof and the install test.

Written in ``shared/kit/`` of EquitySI/vth-community. An entry holds a copy in ``tests/_kit/``: change
``shared/kit/``, then run ``make vendor``. Nothing here is part of an installed package, and nothing
here opens a connection: the venues are the stand-ins of ``shared/<venue>/testing.py``.
"""
