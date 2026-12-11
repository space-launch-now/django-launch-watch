"""A reader that returns canned readings, for tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..types import Hit, KnownLaunch, Reading

NONE_READING = Reading(
    launch_key=None,
    found_net=None,
    precision="day",
    zone=None,
    quote="",
    is_new_launch=False,
    confidence=0.0,
)


class RecordedReader:
    def __init__(self, replies: Mapping[str, Reading]):
        self.replies = dict(replies)
        self.calls: list[tuple[Hit, Sequence[KnownLaunch]]] = []

    def read(self, hit: Hit, candidates: Sequence[KnownLaunch]) -> Reading:
        self.calls.append((hit, candidates))
        return self.replies.get(hit.url, NONE_READING)
