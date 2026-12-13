"""Settle: mark a pending finding `known` when the host already holds the change."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from . import keys, rules
from .cards import is_system
from .compare import compare
from .matching import match_existing_vehicle
from .models import WatchFinding
from .switches import is_running
from .types import KnownLaunch, Reading


def _held(
    finding: WatchFinding, by_key: dict[str, KnownLaunch], launches: list[KnownLaunch]
) -> bool:
    if keys.is_new_key(finding.subject_key):
        # The host may have listed the launch while the finding waited.
        reading = Reading(
            launch_key=None,
            found_net=finding.found_net,
            precision=rules.token_of(finding.precision),
            zone=None,
            quote=finding.quote,
            is_new_launch=True,
            confidence=1.0,
        )
        return match_existing_vehicle(reading, launches, finding.quote).result == "net"
    launch = by_key.get(finding.subject_key)
    if launch is None:
        return False
    if compare(finding, launch) in ("same", "coarser"):
        return True  # the host already holds this time
    stamp = finding.published_at or finding.first_seen_at
    # A NET change or a Launch Library update newer than the story already covers it.
    return any(
        t is not None and t >= stamp for t in (launch.last_net_change_at, launch.last_update_at)
    )


def settle(launches: Iterable[KnownLaunch], now: datetime) -> int:
    """Mark pending findings `known` when the launch's NET, its NET-change history or an update
    newer than the finding already holds the change. Returns how many were marked.

    The 30-minute wait (SETTLE_MIN) is applied by `send_due_cards`: a finding is cardable only
    when `first_seen_at + SETTLE_MIN <= now` and a source that counts is on it, so late
    sources can still join `extra_sources`. Run `settle` before `send_due_cards`.
    """
    if not is_running(now):
        return 0
    launches = list(launches)
    by_key = {launch.key: launch for launch in launches}
    marked = 0
    pending = WatchFinding.objects.filter(
        state=WatchFinding.State.PENDING, card_claimed_at__isnull=True
    )
    for finding in pending:
        if is_system(finding):
            continue
        try:
            held = _held(finding, by_key, launches)
        except ValueError:  # a precision the settings no longer know: leave it for a person
            continue
        if held:
            WatchFinding.objects.filter(pk=finding.pk, state=WatchFinding.State.PENDING).update(
                state=WatchFinding.State.KNOWN
            )
            marked += 1
    return marked
