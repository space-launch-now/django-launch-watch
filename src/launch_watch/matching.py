"""Candidates for a hit, and the new-launch rule (plan section 7). Pure."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from .types import Hit, KnownLaunch, Reading

SAME_VEHICLE_DAYS = 7
NEAR_MISS_DAYS = 30


def _contains(text: str, term: str) -> bool:
    term = term.strip()
    if not term:
        return False
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None


def _terms(launch: KnownLaunch) -> list[str]:
    return [launch.name, *launch.aliases]


def _hinted_keys(hit: Hit) -> set[str]:
    hints = hit.hints or {}
    keys = hints.get("launch_ids") or []
    if isinstance(keys, str):
        keys = [keys]
    return {str(k) for k in keys}


def candidates_for(hit: Hit, launches: Iterable[KnownLaunch], n: int = 3) -> list[KnownLaunch]:
    """Up to n launches nearest to the hit's publish date by NET, among those whose name or
    alias appears in the hit text (case-insensitive, whole word).

    A launch id in hit.hints["launch_ids"] adds that launch to the pool. It is a hint only: it
    does not rank above a launch that is nearer, and the reader must still confirm it.
    """
    hinted = _hinted_keys(hit)
    pool = [
        launch
        for launch in launches
        if launch.key in hinted or any(_contains(hit.text, t) for t in _terms(launch))
    ]
    pool.sort(key=lambda launch: (abs(launch.net - hit.published_at), launch.key))
    return pool[:n]


@dataclass(frozen=True)
class MatchResult:
    """result is "new_launch", "net" or "possible_new_launch".

    "net": the reading is for a listed launch; `reading` is the reading turned into a NET
    reading for `launch`. "possible_new_launch": `listed_name` is the near miss, `reading` is
    unchanged. "new_launch": no listed launch fits.
    """

    result: str
    reading: Reading
    launch: KnownLaunch | None = None
    listed_name: str | None = None


def match_existing_vehicle(
    reading: Reading, launches: Sequence[KnownLaunch], text: str = ""
) -> MatchResult:
    """Tell a new launch from a launch listed under another name.

    Looked at in the reading's quote and in `text` (the hit text). In order:
    1. A launch with the same vehicle named in the text and a NET within 7 days of the found
       date, or any name or alias (not the vehicle) named in the text, is the same launch:
       result "net".
    2. A launch with the same vehicle named in the text and a NET within 30 days of the found
       date is a near miss: result "possible_new_launch", with its name.
    3. Otherwise "new_launch".

    With no found date, only the alias rule applies. The nearest launch wins in each step.
    """
    haystack = f"{reading.quote}\n{text}"
    found = reading.found_net

    def distance(launch: KnownLaunch):
        return abs(launch.net - found) if found is not None else timedelta(0)

    ordered = sorted(launches, key=lambda launch: (distance(launch), launch.key))

    near: list[KnownLaunch] = []
    miss: list[KnownLaunch] = []
    for launch in ordered:
        alias_hit = any(_contains(haystack, t) for t in _terms(launch))
        vehicle_hit = _contains(haystack, launch.vehicle)
        if alias_hit:
            near.append(launch)
        elif vehicle_hit and found is not None:
            gap = abs(launch.net - found)
            if gap <= timedelta(days=SAME_VEHICLE_DAYS):
                near.append(launch)
            elif gap <= timedelta(days=NEAR_MISS_DAYS):
                miss.append(launch)
    if near:
        launch = near[0]
        turned = dataclasses.replace(reading, launch_key=launch.key, is_new_launch=False)
        return MatchResult("net", turned, launch=launch)
    if miss:
        return MatchResult("possible_new_launch", reading, launch=miss[0], listed_name=miss[0].name)
    return MatchResult("new_launch", reading)
