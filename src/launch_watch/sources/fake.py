"""A fixed source for tests."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime

from ..rules import normalise_url
from ..types import FetchPlan, Hit


class FakeSource:
    def __init__(
        self,
        hits: Iterable[Hit],
        kind: str = "fake",
        story_key_of: Callable[[Hit], str] | None = None,
    ):
        self.hits = list(hits)
        self.kind = kind
        self.story_key_of = story_key_of or (lambda hit: normalise_url(hit.url))
        self.calls: list[tuple[datetime, FetchPlan]] = []

    def fetch(self, since: datetime, plan: FetchPlan) -> list[Hit]:
        self.calls.append((since, plan))
        return [h for h in self.hits if h.published_at >= since]
