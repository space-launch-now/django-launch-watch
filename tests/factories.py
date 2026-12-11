"""Invented data for the tests."""

from __future__ import annotations

from datetime import UTC, datetime

from launch_watch import Hit, KnownLaunch, Reading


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
