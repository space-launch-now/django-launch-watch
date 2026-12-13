"""Off switches: the ENABLED setting, and WatchSwitch rows for one source kind or `all`."""

from __future__ import annotations

from datetime import datetime

from . import conf
from .models import WatchSwitch


def _is_off(key: str, now: datetime) -> bool:
    row = WatchSwitch.objects.filter(key=key).first()
    if row is None or row.enabled:
        return False
    return row.until is None or row.until > now  # a timed switch ends by itself


def is_running(now: datetime) -> bool:
    """False when ENABLED is false or the `all` switch is off: the whole pipeline stops."""
    return bool(conf.get("ENABLED")) and not _is_off("all", now)


def source_enabled(kind: str, now: datetime) -> bool:
    return is_running(now) and not _is_off(kind, now)


def disable(
    key: str, reason: str, by: str, now: datetime, *, until: datetime | None = None
) -> WatchSwitch:
    """Turn a source kind (or `all`) off. With `until` the switch ends at that time."""
    row, _ = WatchSwitch.objects.update_or_create(
        key=key,
        defaults={
            "enabled": False,
            "reason": reason,
            "set_by": by,
            "set_at": now,
            "until": until,
        },
    )
    return row


def enable(key: str, now: datetime, by: str = "") -> WatchSwitch:
    row, _ = WatchSwitch.objects.update_or_create(
        key=key,
        defaults={"enabled": True, "reason": "", "set_by": by, "set_at": now, "until": None},
    )
    return row
