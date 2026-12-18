"""Read hits with the reader, then check them in code (plan sections 7 to 9).

The reader only extracts. Every rule here is code: the quote check, the zone, the window start,
the precision, the new-launch rule and the community rule. Nothing here writes a NET or makes a
launch: the only rows written are launch_watch's own.
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

from . import conf, keys, rules
from .compare import compare
from .matching import candidates_for, match_existing_vehicle
from .models import WatchFinding
from .spend import charge, is_capped, model_cost_usd
from .switches import is_running
from .types import Hit, KnownLaunch, Reader, Reading


@dataclass(frozen=True)
class Drop:
    hit: Hit
    reason: str


@dataclass
class ReadResult:
    findings: list[WatchFinding] = field(default_factory=list)
    drops: list[Drop] = field(default_factory=list)


def source_id_of(hit: Hit) -> str:
    """The handle for X and Bluesky, else the domain. Lower case. Used for SourceScore."""
    if hit.source_kind in ("x", "bluesky") and hit.author:
        return hit.author.lstrip("@").lower()
    return (urlsplit(hit.url).hostname or "").lower().removeprefix("www.")


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def new_launch_key(reading: Reading, found_net: datetime, launches: Sequence[KnownLaunch]) -> str:
    """`new:` plus a hash of the vehicle, the payload and the day (plan section 6.2).

    The reader gives the vehicle and payload. With neither, the quote stands in, so two
    different new launches on one day never share a key. `launches` is kept for the callers.
    """
    vehicle, payload = _norm(reading.vehicle), _norm(reading.payload)
    if not vehicle and not payload:
        vehicle = _norm(reading.quote)
    basis = f"{vehicle}|{payload}|{found_net:%Y-%m-%d}"
    return keys.new_key(hashlib.sha1(basis.encode()).hexdigest()[:16])  # noqa: S324 - not security


def _extra(hit: Hit) -> dict[str, str]:
    return {"type": hit.source_type, "url": hit.url, "source_id": source_id_of(hit)}


def _known_urls(row: WatchFinding) -> set[str]:
    return {row.url, *(e.get("url", "") for e in row.extra_sources or [])}


def _store(
    subject_key: str,
    found_net: datetime,
    fields: dict,
    hit: Hit,
    story_key: str,
    copies: Sequence[Hit],
    now: datetime,
) -> WatchFinding:
    """One row per (subject_key, found_net). A rerun finds the row and does not duplicate it."""
    lead = hit.source_type == "community"
    row, created = WatchFinding.objects.get_or_create(
        subject_key=subject_key,
        found_net=found_net,
        defaults={
            **fields,
            "url": hit.url,
            "source_kind": hit.source_kind,
            "source_type": hit.source_type,
            "story_key": story_key,
            "source_id": source_id_of(hit),
            "first_seen_at": now,
            "published_at": hit.published_at,
            "mode": conf.get("MODE"),
            "extra_sources": [_extra(c) for c in copies],
            **(
                {"state": WatchFinding.State.DROPPED, "drop_reason": "community_lead"}
                if lead and not fields.get("drop_reason")
                else {}
            ),
        },
    )
    if created or row.drop_reason == "no_change":
        return row
    extras = list(row.extra_sources or [])
    known = _known_urls(row)
    upgrade = (
        not lead and row.state == WatchFinding.State.DROPPED and row.drop_reason == "community_lead"
    )
    if upgrade:
        # A better source for a lead: it becomes the card's source; the lead goes last.
        extras.append({"type": row.source_type, "url": row.url, "source_id": row.source_id})
        row.url, row.source_kind, row.source_type = hit.url, hit.source_kind, hit.source_type
        row.story_key, row.source_id = story_key, source_id_of(hit)
        row.quote, row.published_at = fields["quote"], hit.published_at
        row.first_seen_at = now  # the wait starts when a source that can card arrives
        row.state, row.drop_reason = WatchFinding.State.PENDING, ""
        known = {row.url, *(e["url"] for e in extras)}
    for item in [hit, *copies]:
        if item.url not in known:
            extras.append(_extra(item))
            known.add(item.url)
    row.extra_sources = extras
    row.save()
    return row


def read_hits(
    hits: Iterable[Hit],
    launches: Sequence[KnownLaunch],
    reader: Reader,
    now: datetime,
    *,
    copies: Mapping[str, Sequence[Hit]] | None = None,
    story_keys: Mapping[str, str] | None = None,
) -> ReadResult:
    """Ask the reader about each hit, then check the answer in code.

    Drop reasons: `model_cap`, `no_date`, `no_match`, `unknown_launch`, `quote_not_in_text`,
    `no_zone`, `date_out_of_range`, `stale`. A finding that agrees with the NET we hold is
    stored as state dropped, reason `no_change`. A finding from a community source alone is
    stored as state dropped, reason `community_lead`, and a later better source for the same
    change upgrades it.
    `copies` and `story_keys` come from `Collected.read_kwargs()`.
    """
    result = ReadResult()
    if not is_running(now):
        return result
    launches = list(launches)
    by_key = {launch.key: launch for launch in launches}
    copies = copies or {}
    story_keys = story_keys or {}
    seen: set[int] = set()

    def drop(hit: Hit, reason: str) -> None:
        result.drops.append(Drop(hit, reason))

    for hit in hits:
        if is_capped("model", now):
            drop(hit, "model_cap")
            continue
        candidates = candidates_for(hit, launches)
        reading = _read(reader, hit, candidates, now)
        reading = rules.window_start(reading)
        if reading.found_net is None:
            drop(hit, "no_date")
            continue
        if not rules.quote_in_text(reading.quote, hit.text):
            drop(hit, "quote_not_in_text")
            continue
        try:
            found = rules.to_utc(reading.found_net, reading.zone, reading.precision)
        except OverflowError:  # the zone shifts the date past either end of datetime
            drop(hit, "date_out_of_range")
            continue
        if found is None:
            drop(hit, "no_zone")
            continue
        reading = dataclasses.replace(reading, found_net=found, zone=None)
        host_prec = rules.host_precision(reading.precision)
        found = rules.truncate_net(found, host_prec)
        reading = dataclasses.replace(reading, found_net=found)

        launch = by_key.get(reading.launch_key) if reading.launch_key else None
        if reading.launch_key and launch is None:
            drop(hit, "unknown_launch")
            continue
        listed_name = ""
        if launch is not None:
            reading = dataclasses.replace(reading, is_new_launch=False)
        elif reading.is_new_launch:
            match = match_existing_vehicle(reading, launches, hit.text)
            if match.result == "net":
                launch, reading = match.launch, match.reading
            elif match.result == "possible_new_launch":
                listed_name = match.listed_name or ""
                launch = None
        else:
            drop(hit, "no_match")
            continue

        fields = {
            "precision": host_prec,
            "quote": reading.quote.strip(),
        }
        if launch is not None:
            if rules.is_stale(hit, launch):
                drop(hit, "stale")
                continue
            subject = launch.key
            fields.update(
                held_net=launch.net, held_precision=launch.net_precision, launch_name=launch.name
            )
            if compare(reading, launch) in ("same", "coarser"):
                fields.update(state=WatchFinding.State.DROPPED, drop_reason="no_change")
        else:
            subject = new_launch_key(reading, found, launches)
            if listed_name:
                near = next((x for x in launches if x.name == listed_name), None)
                fields.update(launch_name=listed_name)
                if near is not None:
                    fields.update(held_net=near.net, held_precision=near.net_precision)

        row = _store(
            subject,
            found,
            fields,
            hit,
            story_keys.get(hit.url) or rules.normalise_url(hit.url),
            list(copies.get(hit.url, [])),
            now,
        )
        if row.pk not in seen:
            seen.add(row.pk)
            result.findings.append(row)
    return result


def _read(reader: Reader, hit: Hit, candidates: list[KnownLaunch], now: datetime) -> Reading:
    """One reader call; charge the model cost from the reader's token counters, if it has any."""
    before = (getattr(reader, "usage_in", 0), getattr(reader, "usage_out", 0))
    try:
        return reader.read(hit, candidates)
    finally:
        spent_in = getattr(reader, "usage_in", 0) - before[0]
        spent_out = getattr(reader, "usage_out", 0) - before[1]
        if spent_in or spent_out:
            charge("model", model_cost_usd(spent_in, spent_out), now)
