"""Export findings as JSON lines (plan decision b)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import TextIO

from .cards import card_kind
from .models import WatchFinding

FIELDS = (
    "id", "subject_key", "found_net", "precision", "held_net", "held_precision", "quote", "url",
    "source_kind", "source_type", "story_key", "source_id", "extra_sources", "first_seen_at",
    "published_at", "state", "drop_reason", "card_claimed_at", "carded_at", "card_error", "mark",
    "marked_by", "marked_at", "launch_name", "mode",
)  # fmt: skip


def _plain(value):
    return value.isoformat() if isinstance(value, datetime) else value


def export_findings(since: datetime, out: TextIO) -> int:
    """Write one JSON object per finding first seen at or after `since`. Returns the count.

    Only stored fields: the quote is the only post text. No other text is kept or written.
    """
    count = 0
    for finding in WatchFinding.objects.filter(first_seen_at__gte=since).order_by("id"):
        row = {name: _plain(getattr(finding, name)) for name in FIELDS}
        row["kind"] = card_kind(finding)
        out.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        count += 1
    return count
