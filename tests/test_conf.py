import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from launch_watch import conf


def test_defaults():
    assert conf.get("ENABLED") is False
    assert conf.get("MODE") == "shadow"
    assert conf.get("X_ACCOUNTS") == [
        "RocketLab", "ulalaunch", "Fireflyspace", "Arianespace", "blueorigin", "SpaceX",
    ]  # fmt: skip
    assert conf.get("BLUESKY_HANDLES") == ["spaceflightnow.com", "nasaspaceflight.com"]
    assert conf.get("X_READ_CAP") == 3000
    assert conf.get("SEARCH_CAP") == 900
    assert conf.get("MODEL_CAP_USD") == 10
    assert conf.get("SETTLE_MIN") == 30
    assert conf.get("SOURCE_TYPES") == {}
    assert conf.get("REQUEST_TIMEOUT") == 30
    assert conf.get("BLOCK_OFF_HOURS") == 6
    assert conf.get("PRICES")["x_read_usd"] == 0.005
    assert conf.get("PRICES")["search_credit"] == 1


def test_cadence_in_seconds():
    cadence = conf.get("CADENCE")
    assert cadence["within_7d"] == 6 * 3600  # 4 a day
    assert cadence["within_30d"] == 86400
    assert cadence["within_90d"] == 7 * 86400
    assert cadence["beyond"] == 30 * 86400


def test_precision_defaults_are_identity_over_seven_tokens():
    order = conf.get("PRECISION_ORDER")
    assert order == ["year", "half", "quarter", "month", "day", "hour", "minute"]
    assert conf.get("PRECISION_MAP") == {t: t for t in order}


def test_unknown_key_raises():
    with pytest.raises(KeyError):
        conf.get("NOPE")


@override_settings(LAUNCH_WATCH={"ENABLED": True, "SETTLE_MIN": 5})
def test_override():
    assert conf.get("ENABLED") is True
    assert conf.get("SETTLE_MIN") == 5
    assert conf.get("SEARCH_CAP") == 900


@override_settings(LAUNCH_WATCH={"MODE": "live"})
def test_mode_live_allowed():
    assert conf.get("MODE") == "live"


@override_settings(LAUNCH_WATCH={"MODE": "yolo"})
def test_mode_bad_value_raises():
    with pytest.raises(ImproperlyConfigured):
        conf.get("MODE")


def test_no_setting_evades_blocks():
    banned = ("cookie", "proxy", "login", "evade", "evasion", "spoof", "user_agent", "password")
    for name in conf.DEFAULTS:
        assert not any(word in name.lower() for word in banned), name
