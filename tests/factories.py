"""Invented data for the tests."""

from __future__ import annotations

from datetime import UTC, datetime

from launch_watch import (
    FakeSource,
    FetchPlan,
    Hit,
    KnownLaunch,
    Reading,
    RecordedReader,
    SourceBlocked,
)


def dt(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def launch(**kw) -> KnownLaunch:
    base = {
        "key": "L1",
        "name": "Zephyr 7",
        "aliases": ["Zephyr Seven", "Orion Relay A"],
        "net": dt(2027, 3, 3),
        "net_precision": "day",
        "last_net_change_at": None,
        "last_update_at": None,
        "provider": "Acme Launch",
        "pad": "Pad Nine",
        "vehicle": "Condor 2",
    }
    base.update(kw)
    return KnownLaunch(**base)


def hit(**kw) -> Hit:
    base = {
        "url": "https://news.example.com/a",
        "source_kind": "snapi",
        "source_type": "second_party",
        "published_at": dt(2027, 2, 1),
        "text": "Nothing here.",
        "author": "writer",
    }
    base.update(kw)
    return Hit(**base)


def reading(**kw) -> Reading:
    base = {
        "launch_key": "L1",
        "found_net": dt(2027, 3, 5),
        "precision": "day",
        "zone": None,
        "quote": "Launch is now March 5",
        "is_new_launch": False,
        "confidence": 0.9,
    }
    base.update(kw)
    return Reading(**base)


class CountingSource(FakeSource):
    """A fake source that counts reads or searches like XSource and TavilySource do."""

    def __init__(self, hits=(), kind="x", counter="reads_used", per_fetch=0, **kw):
        super().__init__(hits, kind=kind, **kw)
        self.counter = counter
        self.per_fetch = per_fetch
        setattr(self, counter, 0)

    def fetch(self, since, plan):
        setattr(self, self.counter, getattr(self, self.counter) + self.per_fetch)
        return super().fetch(since, plan)


class BlockedSource(FakeSource):
    def fetch(self, since, plan):
        self.calls.append((since, plan))
        raise SourceBlocked(self.kind, 429, "https://example.invalid/api")


class CostReader(RecordedReader):
    """A recorded reader with token counters, like AnthropicReader."""

    def __init__(self, replies, tokens_in=0, tokens_out=0):
        super().__init__(replies)
        self.usage_in = 0
        self.usage_out = 0
        self.tokens_in, self.tokens_out = tokens_in, tokens_out

    def read(self, hit, candidates):
        self.usage_in += self.tokens_in
        self.usage_out += self.tokens_out
        return super().read(hit, candidates)


def plan_for(*kinds, since=None, buckets=("within_7d",)) -> dict[str, FetchPlan]:
    return {k: FetchPlan(since=since or dt(2027, 1, 1), buckets=tuple(buckets)) for k in kinds}
