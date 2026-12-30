"""What the rules ALG-R9 and ALG-R11 give for an order of the harness, in exact fractions.

Written from the text of the rules, apart from the code under test. Times are seconds after the
window's start, so a session ``k`` days earlier is the bars with ``0 < time + k days <= span``."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from fractions import Fraction

from harness import DAY, Order


def shares_of(order: Order) -> tuple[int, list[Fraction] | None]:
    """How many sessions the profile has, and the share of the volume in each bucket; ``None`` when
    there is no session, a bucket is empty or the window is longer than 24 hours."""
    interval, n = order["interval"], order["span"] // order["interval"]
    if order["span"] > DAY:
        return 0, None
    sessions: list[dict[int, Fraction]] = []
    oldest = max((-at for at, _ in order["bars"]), default=0)
    for days in range(1, oldest // DAY + 2):
        volumes: dict[int, Fraction] = {}
        for at, volume in order["bars"]:
            after = at + DAY * days
            if at < 0 and 0 < after <= n * interval:
                bucket = -(-after // interval) - 1
                volumes[bucket] = volumes.get(bucket, Fraction(0)) + Fraction(volume)
        if volumes:
            sessions.append(volumes)
    used = sessions[: order["options"].get("lookback_days", 5)]
    if not used or any(session.get(index, 0) <= 0 for session in used for index in range(n)):
        return len(used), None
    volumes_of = [sum(session[index] for session in used) for index in range(n)]
    return len(used), [Fraction(volume, sum(volumes_of)) for volume in volumes_of]


def quantities_of(qty: str, step: str, shares: Sequence[Fraction]) -> list[Decimal]:
    """The floor of each exact share on the step, and the rest on the last slice."""
    lots = Fraction(qty) / Fraction(step)
    whole = [int(lots * share // 1) * Decimal(step) for share in shares[:-1]]
    return [*whole, Decimal(qty) - sum(whole)]


def uniform(n: int) -> list[Fraction]:
    return [Fraction(1, n)] * n


def profile_of(order: Order) -> list[Fraction] | None:
    """The shares that the plan uses, with the fallback; ``None`` is ``EXEC_NO_PROFILE``."""
    sessions, shares = shares_of(order)
    if sessions >= 3 and shares is not None:
        return shares
    if order["options"].get("fallback") == "twap":
        return uniform(order["span"] // order["interval"])
    return None
