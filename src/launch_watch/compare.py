"""Compare a found NET with the NET we hold. Pure (plan section 9)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from . import rules
from .types import KnownLaunch, Reading


def _subject(item: Any) -> tuple[datetime | None, str, bool]:
    """Return (found_net in UTC, host precision, is_new) for a Reading or a WatchFinding."""
    if isinstance(item, Reading):
        is_new = item.is_new_launch or item.launch_key is None
        found = item.found_net
        if found is not None and found.tzinfo is None:
            found = rules.to_utc(found, item.zone, item.precision)
            if found is None:
                raise ValueError("found_net has no usable zone at minute or hour precision")
        return found, rules.host_precision(item.precision), is_new
    # A WatchFinding, or anything with found_net, precision (host value) and subject_key.
    return item.found_net, item.precision, str(item.subject_key).startswith("new:")


def compare(item: Any, launch: KnownLaunch | None) -> str:
    """Compare a found NET with a launch. Returns one of:

    - "new": the item is a new launch (a Reading with is_new_launch or no launch_key, or a
      finding whose subject_key starts with "new:"), or launch is None.
    - "same": the two times are equal at the coarser of the two precisions, and the found
      precision is not coarser than the held one. A finer find that agrees with the held
      NET ("March 3 14:05" against a held "March 3") is also "same".
    - "coarser": the found precision is strictly coarser than the held one and the held NET
      falls inside the found period ("March" against a held "March 3"). It is not a change.
    - "changed": the times differ at the coarser of the two precisions.

    A Reading carries a reader token as precision and may hold a naive time with a zone; both
    are converted. A WatchFinding already holds UTC and a host precision value. Raises
    ValueError if the found time is missing or has no usable zone at hour or minute level.
    """
    found, found_prec, is_new = _subject(item)
    if is_new or launch is None:
        return "new"
    if found is None:
        raise ValueError("compare needs a found_net")
    if not rules.same_at_precision(found, launch.net, found_prec, launch.net_precision):
        return "changed"
    if rules.rank(found_prec) < rules.rank(launch.net_precision):
        return "coarser"
    return "same"
