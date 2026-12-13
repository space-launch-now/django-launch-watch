"""Pure rules. Code decides, not the model. No Django models, no network."""

from __future__ import annotations

import dataclasses
import re
import unicodedata
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import conf
from .types import Hit, KnownLaunch, Reading

# ---- quote check -------------------------------------------------------------------------

_QUOTE_MAP = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2032": "'",
        "\u2033": '"',
    }
)


def _normalise_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(_QUOTE_MAP)
    return " ".join(value.split())


def quote_in_text(quote: str, text: str) -> bool:
    """True if the quote is in the text, after whitespace and unicode quotes are normalised.

    The check is case-sensitive. An empty quote never passes.
    """
    needle = _normalise_text(quote)
    if not needle:
        return False
    return needle in _normalise_text(text)


# ---- precision ---------------------------------------------------------------------------

_FINE_TOKENS = ("hour", "minute")


def precision_order() -> list[str]:
    return list(conf.get("PRECISION_ORDER"))


def rank(precision: str) -> int:
    """Position of a host precision value in PRECISION_ORDER (0 is the coarsest)."""
    try:
        return precision_order().index(precision)
    except ValueError:
        raise ValueError(f"Unknown precision {precision!r}; not in PRECISION_ORDER") from None


def host_precision(token: str) -> str:
    """Map a reader token to the host's value through PRECISION_MAP."""
    mapping = conf.get("PRECISION_MAP")
    try:
        return mapping[token]
    except KeyError:
        raise ValueError(f"Unknown reader precision {token!r}; not in PRECISION_MAP") from None


def token_of(precision: str) -> str:
    """The reader token for a host precision value (the inverse of PRECISION_MAP)."""
    for token, value in conf.get("PRECISION_MAP").items():
        if value == precision:
            return token
    raise ValueError(f"Unknown precision {precision!r}; no reader token maps to it")


def coarser_of(a: str, b: str) -> str:
    """The coarser of two host precision values. On a tie, the first."""
    return a if rank(a) <= rank(b) else b


def truncate_net(net: datetime, precision: str) -> datetime:
    """Reduce a datetime to the start of the period of a host precision value (in UTC)."""
    if net.tzinfo is not None:
        net = net.astimezone(UTC)
    token = token_of(precision)
    if token == "year":
        return net.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    if token == "half":
        month = 1 if net.month <= 6 else 7
        return net.replace(month=month, day=1, hour=0, minute=0, second=0, microsecond=0)
    if token == "quarter":
        month = ((net.month - 1) // 3) * 3 + 1
        return net.replace(month=month, day=1, hour=0, minute=0, second=0, microsecond=0)
    if token == "month":
        return net.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if token == "day":
        return net.replace(hour=0, minute=0, second=0, microsecond=0)
    if token == "hour":
        return net.replace(minute=0, second=0, microsecond=0)
    if token == "minute":
        return net.replace(second=0, microsecond=0)
    raise ValueError(f"Unknown precision token {token!r}")


def same_at_precision(found: datetime, held: datetime, found_prec: str, held_prec: str) -> bool:
    """Compare two times at the coarser of the two precisions (host values)."""
    level = coarser_of(found_prec, held_prec)
    return truncate_net(found, level) == truncate_net(held, level)


# ---- zones -------------------------------------------------------------------------------

_ABBREVIATIONS = {
    "UTC": 0, "GMT": 0, "Z": 0, "UT": 0,
    "EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6, "PST": -8, "PDT": -7,
    "AKST": -9, "AKDT": -8, "HST": -10,
    "CET": 1, "CEST": 2, "EET": 2, "EEST": 3, "WET": 0, "WEST": 1, "BST": 1,
    "MSK": 3, "JST": 9, "KST": 9, "NZST": 12, "NZDT": 13, "AEST": 10, "AEDT": 11,
}  # fmt: skip
_OFFSET = re.compile(r"^(?:UTC|GMT)?\s*([+\-\u2212])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def parse_zone(zone: str | None):
    """A tzinfo for a zone name (IANA, abbreviation or offset), or None if unknown."""
    if not zone or not zone.strip():
        return None
    name = zone.strip()
    upper = name.upper()
    if upper in _ABBREVIATIONS:
        return timezone(timedelta(hours=_ABBREVIATIONS[upper]))
    match = _OFFSET.match(name)
    if match:
        sign = -1 if match.group(1) in "-\u2212" else 1
        hours, minutes = int(match.group(2)), int(match.group(3) or 0)
        if hours > 14 or minutes > 59:
            return None
        return timezone(sign * timedelta(hours=hours, minutes=minutes))
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def to_utc(found_net: datetime, zone: str | None, precision: str) -> datetime | None:
    """Return the found time in UTC, or None if it must be dropped.

    precision is a reader token. An aware time is converted as it is. A naive time is read in
    the zone the reader gave. With no zone, or an unknown one: hour and minute precision return
    None (drop); day or coarser is kept and read as UTC. A day-or-coarser time with a zone
    keeps its date as written (no shift of the date by the zone).
    """
    if found_net.tzinfo is not None:
        return found_net.astimezone(UTC)
    fine = precision in _FINE_TOKENS
    if not fine:
        return found_net.replace(tzinfo=UTC)
    tz = parse_zone(zone)
    if tz is None:
        return None
    return found_net.replace(tzinfo=tz).astimezone(UTC)


def window_start(reading: Reading) -> Reading:
    """A window becomes its start, at hour precision, never finer."""
    if not reading.is_window or reading.found_net is None:
        return reading
    start = reading.found_net.replace(minute=0, second=0, microsecond=0)
    return dataclasses.replace(reading, found_net=start, precision="hour")


# ---- source type and age -----------------------------------------------------------------

_X_HOSTS = {"x.com", "twitter.com"}


def _host_and_handle(value: str) -> tuple[str, str]:
    value = value.strip()
    if "/" in value or "://" in value:
        parts = urlsplit(value if "://" in value else f"//{value}")
        host = (parts.hostname or "").lower()
        segments = [s for s in parts.path.split("/") if s]
        handle = segments[0].lower() if segments and host.removeprefix("www.") in _X_HOSTS else ""
        return host, handle
    return value.lstrip("@").lower(), ""


def source_type_of(url_or_handle: str) -> str:
    """first_party, second_party or community, from SOURCE_TYPES. Unknown is community."""
    table = {k.lstrip("@").lower(): v for k, v in conf.get("SOURCE_TYPES").items()}
    host, handle = _host_and_handle(url_or_handle)
    if handle and handle in table:
        return _valid_type(table[handle])
    parts = host.split(".")
    for i in range(len(parts)):  # the host, then each parent domain
        key = ".".join(parts[i:])
        if key in table:
            return _valid_type(table[key])
    return "community"


def _valid_type(value: str) -> str:
    return value if value in conf.SOURCE_TYPE_VALUES else "community"


def is_stale(hit: Hit, launch: KnownLaunch) -> bool:
    """True if the hit was published before the launch's last known NET change."""
    if launch.last_net_change_at is None:
        return False
    return hit.published_at < launch.last_net_change_at


# ---- story key ---------------------------------------------------------------------------

_TRACKING = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src"}


def normalise_url(url: str) -> str:
    """A stable form of a URL: no scheme, tracking parameters, fragment or trailing slash."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    if parts.port:
        host = f"{host}:{parts.port}"
    path = parts.path.rstrip("/")
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING
    )
    result = f"{host}{path}"
    if query:
        result += "?" + urlencode(query)
    return result
