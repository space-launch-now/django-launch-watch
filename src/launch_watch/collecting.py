"""Call the sources: caps, blocks, stale hits and copies of one story."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import conf, rules
from .cards import write_system_finding
from .matching import candidates_for
from .models import WatchRun
from .sources import SourceBlocked, SourceError
from .spend import COUNTER_ATTRS, charge, is_capped, remaining
from .switches import disable, source_enabled
from .types import FetchPlan, Hit, KnownLaunch, Source

BOT = "launch_watch"


@dataclass
class Collected:
    hits: list[Hit] = field(default_factory=list)
    # kept hit url -> the later copies of the same story (their url and source type)
    copies: dict[str, list[Hit]] = field(default_factory=dict)
    # kept hit url -> its story key
    story_keys: dict[str, str] = field(default_factory=dict)
    # source kind -> why it gave nothing: "capped", "off", "blocked" or an error text
    skipped: dict[str, str] = field(default_factory=dict)

    def read_kwargs(self) -> dict:
        """The keyword arguments for `read_hits`."""
        return {"copies": self.copies, "story_keys": self.story_keys}


def _stamp_runs(kind: str, plan: FetchPlan, now: datetime) -> None:
    for bucket in plan.buckets:
        WatchRun.objects.update_or_create(
            source_kind=kind, bucket=bucket, defaults={"last_run_at": now}
        )


def _block(kind: str, error: SourceBlocked, now: datetime) -> None:
    hours = conf.get("BLOCK_OFF_HOURS")
    until = now + timedelta(hours=hours)
    disable(kind, f"blocked: HTTP {error.status}", BOT, now, until=until)
    write_system_finding(
        f"off:{kind}:{now:%Y%m%d%H%M%S}",
        now,
        kind,
        f"The {kind} source refused the request (HTTP {error.status}). It is off for "
        f"{hours} hours. The module does not retry and does not work around the block.",
        now,
    )


def collect(
    sources: Sequence[Source],
    plan: Mapping[str, FetchPlan],
    now: datetime,
    launches: Iterable[KnownLaunch] | None = None,
) -> Collected:
    """Call each enabled source that is in the plan.

    Before a source: skip it if it is off or its monthly cap is spent. After it: charge the
    reads or searches it used (even when it failed: a refused call may be billed). A refusal
    (HTTP 401, 403, 429 or a captcha) ends that source's step, switches it off for
    BLOCK_OFF_HOURS and writes one card. There is no retry and no workaround.

    With `launches`, a hit that names a launch and was published before that launch's last
    known NET change is dropped. Copies of one story (same `story_key_of`) collapse to the
    first by publish time; the others are kept in `Collected.copies`.
    """
    result = Collected()
    launches = list(launches or [])
    found: list[tuple[Hit, str]] = []
    for source in sources:
        kind = source.kind
        source_plan = plan.get(kind)
        if source_plan is None:
            continue
        if not source_enabled(kind, now):
            result.skipped[kind] = "off"
            continue
        if is_capped(kind, now):
            result.skipped[kind] = "capped"
            continue
        counter = COUNTER_ATTRS.get(kind)
        before = getattr(source, counter, 0) if counter else 0
        _give_budget(source, kind, now)
        try:
            hits = list(source.fetch(source_plan.since, source_plan))
        except SourceBlocked as exc:
            _charge_used(source, kind, counter, before, now)
            _block(kind, exc, now)
            result.skipped[kind] = "blocked"
            continue
        except SourceError as exc:
            _charge_used(source, kind, counter, before, now)
            result.skipped[kind] = f"error: {exc}"
            continue
        _charge_used(source, kind, counter, before, now)
        _stamp_runs(kind, source_plan, now)
        found.extend((hit, source.story_key_of(hit)) for hit in hits)

    seen: dict[str, Hit] = {}
    for hit, story in sorted(found, key=lambda pair: pair[0].published_at):
        if _is_stale(hit, launches):
            continue
        kept = seen.get(story)
        if kept is None:
            seen[story] = hit
            result.hits.append(hit)
            result.story_keys[hit.url] = story
        else:
            result.copies.setdefault(kept.url, []).append(hit)
    return result


def _give_budget(source, kind: str, now: datetime) -> None:
    """Give a metered source its month's remaining budget, in its own unit (the cap is hard)."""
    set_budget = getattr(source, "set_budget", None)
    if set_budget is None or kind not in COUNTER_ATTRS:
        return
    left = remaining(kind, now)
    if kind == "search":
        credit = conf.get("PRICES")["search_credit"]
        left = left / credit if credit > 0 else left
    set_budget(left)


def _charge_used(source, kind: str, counter: str | None, before: int, now: datetime) -> None:
    if not counter:
        return
    spent = getattr(source, counter, 0) - before
    if spent > 0:
        credit = conf.get("PRICES")["search_credit"] if kind == "search" else 1
        charge(kind, spent * credit, now)


def _is_stale(hit: Hit, launches: list[KnownLaunch]) -> bool:
    matched = candidates_for(hit, launches)
    return bool(matched) and all(rules.is_stale(hit, launch) for launch in matched)
