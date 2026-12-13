"""Subject-key prefixes and builders. A finding's `subject_key` is a launch key, or one of these."""

from __future__ import annotations

from datetime import date, datetime

NEW = "new:"  # a possible new launch: the prefix plus a hash
CAP = "cap:"  # a monthly-cap card
OFF = "off:"  # a source-off card
SYSTEM_PREFIXES = (CAP, OFF)


def new_key(digest: str) -> str:
    return f"{NEW}{digest}"


def cap_key(kind: str, month: date) -> str:
    return f"{CAP}{kind}:{month:%Y-%m}"


def off_key(kind: str, now: datetime) -> str:
    return f"{OFF}{kind}:{now:%Y%m%d%H%M%S}"


def is_new_key(subject_key: str) -> bool:
    return str(subject_key).startswith(NEW)


def is_cap_key(subject_key: str) -> bool:
    return str(subject_key).startswith(CAP)


def is_off_key(subject_key: str) -> bool:
    return str(subject_key).startswith(OFF)


def is_system_key(subject_key: str) -> bool:
    return str(subject_key).startswith(SYSTEM_PREFIXES)
