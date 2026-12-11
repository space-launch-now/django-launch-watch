"""django-launch-watch: finds launch date changes and new launches, with sources.

Models are not imported here (Django needs the app registry first). Use
`from launch_watch.models import WatchFinding`.
"""

from . import conf
from .compare import compare
from .matching import MatchResult, candidates_for, match_existing_vehicle
from .readers import AnthropicReader, RecordedReader
from .rules import (
    coarser_of,
    host_precision,
    is_stale,
    normalise_url,
    parse_zone,
    quote_in_text,
    same_at_precision,
    source_type_of,
    to_utc,
    truncate_net,
    window_start,
)
from .sources import (
    BlueskySource,
    FakeSource,
    SnapiSource,
    SourceBlocked,
    SourceError,
    TavilySource,
    XSource,
)
from .types import Card, FetchPlan, Hit, KnownLaunch, Notifier, Reader, Reading, Source

__all__ = [
    "AnthropicReader",
    "BlueskySource",
    "FakeSource",
    "RecordedReader",
    "SnapiSource",
    "SourceBlocked",
    "SourceError",
    "TavilySource",
    "XSource",
    "Card",
    "FetchPlan",
    "Hit",
    "KnownLaunch",
    "MatchResult",
    "Notifier",
    "Reader",
    "Reading",
    "Source",
    "candidates_for",
    "coarser_of",
    "compare",
    "conf",
    "host_precision",
    "is_stale",
    "match_existing_vehicle",
    "normalise_url",
    "parse_zone",
    "quote_in_text",
    "same_at_precision",
    "source_type_of",
    "to_utc",
    "truncate_net",
    "window_start",
]
