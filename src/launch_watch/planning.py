"""What to read now: cadence by distance to NET, grouped by provider (plan section 10)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from . import conf
from .models import WatchRun
from .spend import is_capped, remaining
from .switches import is_running, source_enabled
from .types import FetchPlan, KnownLaunch

SOURCE_KINDS = ("snapi", "x", "bluesky", "search")
# Highest priority first. At the search cap the list is cut from the end: hunts go first, then
# beyond 90 days, then 31 to 90 days. Inside 30 days is kept.
BUCKETS = ("within_7d", "within_30d", "within_90d", "beyond")
HUNT = "hunt"
HUNT_QUERIES = (
    "new orbital rocket launch announced target date",
    "launch date announced first flight rocket",
)
MAX_LOOKBACK = timedelta(days=30)


def bucket_of(launch: KnownLaunch, now: datetime) -> str:
    days = (launch.net - now) / timedelta(days=1)
    if days <= 7:  # a NET in the past is still inside 7 days: it is the one we care about
        return "within_7d"
    if days <= 30:
        return "within_30d"
    if days <= 90:
        return "within_90d"
    return "beyond"


def _cadence(bucket: str) -> timedelta:
    table = conf.get("CADENCE")
    key = "within_30d" if bucket == HUNT else bucket
    return timedelta(seconds=table[key])


def _last_runs(kind: str) -> dict[str, datetime]:
    return {r.bucket: r.last_run_at for r in WatchRun.objects.filter(source_kind=kind)}


def _search_queries(provider: str) -> str:
    return f'"{provider}" launch date NET delay OR slip OR "new target"'


def plan_fetches(launches: Iterable[KnownLaunch], now: datetime) -> dict[str, FetchPlan]:
    """What each enabled source reads now. A source with nothing due is not in the result.

    A bucket (a distance to NET) is due when the source last read it longer ago than the
    cadence. `collect` stamps the buckets in `FetchPlan.buckets` as run. Search gets one query
    per provider per bucket, not per launch, plus broad new-launch hunts, and is cut to the
    searches left this month.
    """
    plans: dict[str, FetchPlan] = {}
    if not is_running(now):
        return plans
    launches = list(launches)
    by_bucket: dict[str, dict[str, None]] = {b: {} for b in BUCKETS}  # provider order kept
    nearest: dict[str, str] = {}
    for launch in sorted(launches, key=lambda item: item.net):
        provider = launch.provider.strip()
        if not provider:
            continue
        nearest.setdefault(provider, bucket_of(launch, now))  # a provider's nearest launch
    for provider, bucket in nearest.items():
        by_bucket[bucket][provider] = None
    present = [b for b in BUCKETS if any(bucket_of(item, now) == b for item in launches)]

    for kind in SOURCE_KINDS:
        if not source_enabled(kind, now):
            continue
        last = _last_runs(kind)
        buckets = [b for b in present if _is_due(last.get(b), b, now)]
        if kind == "search":
            plan = _search_plan(buckets, by_bucket, last, now)
        elif buckets:
            plan = FetchPlan(since=_since(buckets, last, now), buckets=tuple(buckets))
        else:
            plan = None
        if plan is not None:
            plans[kind] = plan
    return plans


def _is_due(last_run: datetime | None, bucket: str, now: datetime) -> bool:
    return last_run is None or now - last_run >= _cadence(bucket)


def _since(buckets: list[str], last: dict[str, datetime], now: datetime) -> datetime:
    starts = [last.get(b) or now - min(_cadence(b), MAX_LOOKBACK) for b in buckets]
    return min(starts)


def _search_plan(
    buckets: list[str],
    by_bucket: dict[str, dict[str, None]],
    last: dict[str, datetime],
    now: datetime,
) -> FetchPlan | None:
    if is_capped("search", now):
        return None
    groups: list[tuple[str, list[str]]] = [
        (b, [_search_queries(p) for p in by_bucket[b]]) for b in buckets if by_bucket[b]
    ]
    if _is_due(last.get(HUNT), HUNT, now):
        groups.append((HUNT, list(HUNT_QUERIES)))
    room = int(remaining("search", now))
    queries: list[str] = []
    included: list[str] = []
    for bucket, items in groups:
        take = items[: max(room, 0)]
        queries.extend(take)
        room -= len(take)
        if len(take) < len(items):
            break  # cut here; lower priority groups (and this one's rest) wait for next month
        included.append(bucket)
    if not queries:
        return None
    starts = [last.get(b) or now - min(_cadence(b), MAX_LOOKBACK) for b, _ in groups]
    return FetchPlan(since=min(starts), queries={"search": queries}, buckets=tuple(included))
