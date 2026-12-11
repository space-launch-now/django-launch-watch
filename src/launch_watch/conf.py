"""The one place that reads the LAUNCH_WATCH settings dict.

There is no setting for a cookie, a proxy, a login, a spoofed user agent or any way around a
block. A source that refuses us is switched off.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

MODES = ("shadow", "live")
SOURCE_TYPE_VALUES = ("first_party", "second_party", "community")
PRECISION_TOKENS = ("year", "half", "quarter", "month", "day", "hour", "minute")

DAY = 24 * 60 * 60

DEFAULTS: dict[str, Any] = {
    "ENABLED": False,
    "MODE": "shadow",
    "X_ACCOUNTS": ["RocketLab", "ulalaunch", "Fireflyspace", "Arianespace", "blueorigin", "SpaceX"],
    "BLUESKY_HANDLES": ["spaceflightnow.com", "nasaspaceflight.com"],
    # Monthly caps: X post reads, web searches, model dollars.
    "X_READ_CAP": 3000,
    "SEARCH_CAP": 900,
    "MODEL_CAP_USD": 10,
    # Minutes a finding waits for other sources before its card is made.
    "SETTLE_MIN": 30,
    # Seconds between checks, by distance to NET.
    "CADENCE": {
        "within_7d": DAY // 4,
        "within_30d": DAY,
        "within_90d": 7 * DAY,
        "beyond": 30 * DAY,
    },
    # Domain or handle -> first_party | second_party | community. Unknown is community.
    "SOURCE_TYPES": {},
    "PRICES": {
        "x_read_usd": 0.005,
        "model_in_per_mtok": 0.10,
        "model_out_per_mtok": 0.50,
        "search_credit": 1,
    },
    "REQUEST_TIMEOUT": 30,
    # Hours a source stays off after it refuses us.
    "BLOCK_OFF_HOURS": 6,
    # Coarsest to finest, in the host's own net_precision values.
    "PRECISION_ORDER": list(PRECISION_TOKENS),
    # Reader token -> host value.
    "PRECISION_MAP": {token: token for token in PRECISION_TOKENS},
}


def get(name: str) -> Any:
    """Return one setting: the host's value if given, else the default."""
    if name not in DEFAULTS:
        raise KeyError(f"Unknown LAUNCH_WATCH setting: {name}")
    user = getattr(settings, "LAUNCH_WATCH", None) or {}
    value = user[name] if name in user else DEFAULTS[name]
    if name == "MODE" and value not in MODES:
        raise ImproperlyConfigured(f"LAUNCH_WATCH MODE must be one of {MODES}, not {value!r}")
    return value
