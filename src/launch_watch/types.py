"""Plain interfaces and value types. No Django, no network."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class KnownLaunch:
    key: str  # the host's launch id as text
    name: str  # mission name
    aliases: Sequence[str]  # payload names, serial, pad, mission number
    net: datetime  # UTC
    net_precision: str  # a value from the host's precision list
    last_net_change_at: datetime | None  # from the host's NET-change history
    last_update_at: datetime | None  # the newest LL update, if the host has it
    provider: str
    pad: str
    # Rocket name, for the new-launch rule (plan section 7). Empty if the host has none.
    vehicle: str = ""


@dataclass(frozen=True)
class Hit:
    url: str
    source_kind: str  # "snapi" | "x" | "bluesky" | "search"
    source_type: str  # "first_party" | "second_party" | "community"
    published_at: datetime
    text: str
    author: str
    # Hints from the source, for example {"launch_ids": ["..."]} from SNAPI. Never proof.
    hints: Mapping[str, Any] = field(default_factory=dict, compare=False, hash=False)


@dataclass(frozen=True)
class Reading:
    launch_key: str | None  # one of the candidates, or None
    found_net: datetime | None
    precision: str  # a reader token: year, half, quarter, month, day, hour, minute
    zone: str | None  # the zone read in the text
    quote: str
    is_new_launch: bool
    confidence: float
    is_window: bool = False  # a NOTAM or marine warning window, not a T-0
    # The rocket and payload the text names, for the key of a new launch (plan section 6.2).
    vehicle: str = ""
    payload: str = ""


@dataclass(frozen=True)
class FetchPlan:
    """What each source kind reads in this run: queries or handles, and the start time."""

    since: datetime
    queries: Mapping[str, Sequence[str]] = field(default_factory=dict, compare=False, hash=False)
    # The cadence buckets this plan covers in full. `collect` stamps them as run.
    buckets: Sequence[str] = field(default=(), compare=False, hash=False)


@dataclass(frozen=True)
class Card:
    title: str
    launch_label: str
    held_net: datetime | None
    found_net: datetime | None
    precision: str
    quote: str
    url: str
    source_type: str
    kind: str  # "net_change" | "new_launch" | "cap" | "source_off"
    text: str
    extra_sources: Sequence[Mapping[str, str]] = ()  # {"type": ..., "url": ...}
    labels: Mapping[str, str] = field(default_factory=dict, compare=False, hash=False)


class Source(Protocol):
    kind: str
    story_key_of: Callable[[Hit], str]

    def fetch(self, since: datetime, plan: FetchPlan) -> Iterable[Hit]: ...


class Reader(Protocol):
    def read(self, hit: Hit, candidates: Sequence[KnownLaunch]) -> Reading: ...


Notifier = Callable[[Card], None]  # raises on failure; the host decides where it goes
