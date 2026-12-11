"""Monthly spend caps (plan decision d). Caps are per calendar month of `now` (UTC)."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

from django.db.models import F

from . import conf
from .cards import write_system_finding
from .models import WatchSpend

CAP_SETTINGS = {"x": "X_READ_CAP", "search": "SEARCH_CAP", "model": "MODEL_CAP_USD"}
UNITS = {"x": "post reads", "search": "searches", "model": "model dollars"}
COUNTER_ATTRS = {"x": "reads_used", "search": "searches_used"}


def month_start(now: datetime) -> date:
    return now.astimezone(UTC).date().replace(day=1)


def cap_of(kind: str) -> float | None:
    name = CAP_SETTINGS.get(kind)
    return float(conf.get(name)) if name else None


def used(kind: str, now: datetime) -> float:
    row = WatchSpend.objects.filter(source_kind=kind, month=month_start(now)).first()
    return row.units if row else 0.0


def remaining(kind: str, now: datetime) -> float:
    """Units left this month. Infinite for a kind with no cap (snapi, bluesky)."""
    cap = cap_of(kind)
    if cap is None:
        return math.inf
    return max(0.0, cap - used(kind, now))


def ensure_cap_card(kind: str, now: datetime) -> bool:
    """Write the one cap card for this source and month. Safe to call any number of times."""
    month = month_start(now)
    cap = cap_of(kind)
    text = (
        f"Monthly cap reached for {kind}: {used(kind, now):g} of {cap:g} {UNITS[kind]} used "
        f"in {month:%Y-%m}. Reading from {kind} stops until next month."
    )
    return write_system_finding(
        f"cap:{kind}:{month:%Y-%m}",
        datetime(month.year, month.month, 1, tzinfo=UTC),
        kind,
        text,
        now,
    )


def is_capped(kind: str, now: datetime) -> bool:
    """True if the source has no budget left this month; writes the cap card the first time."""
    if remaining(kind, now) > 0:
        return False
    ensure_cap_card(kind, now)
    return True


def charge(kind: str, units: float, now: datetime) -> float:
    """Add used units for this month. Returns what is left. Writes the cap card at the cap."""
    cap = cap_of(kind)
    row, _ = WatchSpend.objects.get_or_create(
        source_kind=kind, month=month_start(now), defaults={"cap": cap or 0}
    )
    WatchSpend.objects.filter(pk=row.pk).update(units=F("units") + units, cap=cap or 0)
    left = remaining(kind, now)
    if cap is not None and left <= 0:
        ensure_cap_card(kind, now)
    return left


def model_cost_usd(tokens_in: int, tokens_out: int) -> float:
    prices = conf.get("PRICES")
    return (
        tokens_in / 1_000_000 * prices["model_in_per_mtok"]
        + tokens_out / 1_000_000 * prices["model_out_per_mtok"]
    )
