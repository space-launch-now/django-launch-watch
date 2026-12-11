from dataclasses import replace
from datetime import UTC, datetime, timedelta

from django.test import override_settings

from launch_watch import (
    is_stale,
    normalise_url,
    parse_zone,
    quote_in_text,
    source_type_of,
    to_utc,
    window_start,
)
from tests.factories import dt, hit, launch, reading


def test_quote_found_after_whitespace_normalised():
    assert quote_in_text("moved to  March 5", "Update:\nmoved to\tMarch 5 at dawn")


def test_quote_normalises_curly_quotes():
    assert quote_in_text("it\u2019s \u201cNET March 5\u201d", 'it\'s "NET March 5" now')
    assert quote_in_text('it\'s "NET March 5"', "it\u2019s \u201cNET March 5\u201d now")


def test_quote_is_case_sensitive():
    assert not quote_in_text("net march 5", "NET March 5")


def test_quote_missing_or_empty_fails():
    assert not quote_in_text("March 9", "NET March 5")
    assert not quote_in_text("   ", "NET March 5")


def test_missing_zone_drops_minute_and_hour():
    naive = datetime(2027, 3, 5, 14, 5)
    assert to_utc(naive, None, "minute") is None
    assert to_utc(naive, None, "hour") is None
    assert to_utc(naive, "Mars/Olympus", "minute") is None


def test_missing_zone_keeps_day_and_coarser_as_utc():
    naive = datetime(2027, 3, 5)
    assert to_utc(naive, None, "day") == dt(2027, 3, 5)
    assert to_utc(datetime(2027, 4, 1), None, "quarter") == dt(2027, 4, 1)
    assert to_utc(naive, "EDT", "day") == dt(2027, 3, 5)  # date kept as written


def test_zone_conversion():
    naive = datetime(2027, 3, 5, 14, 5)
    assert to_utc(naive, "UTC", "minute") == dt(2027, 3, 5, 14, 5)
    assert to_utc(naive, "EDT", "minute") == dt(2027, 3, 5, 18, 5)
    assert to_utc(naive, "+02:00", "minute") == dt(2027, 3, 5, 12, 5)
    assert to_utc(naive, "UTC-5", "hour") == dt(2027, 3, 5, 19, 5)
    assert to_utc(naive, "America/Chicago", "minute") == dt(2027, 3, 5, 20, 5)
    assert to_utc(naive, "Pacific/Auckland", "minute") == dt(2027, 3, 5, 1, 5)


def test_aware_time_is_converted_directly():
    aware = datetime(2027, 3, 5, 14, 5, tzinfo=parse_zone("+02:00"))
    assert to_utc(aware, None, "minute") == dt(2027, 3, 5, 12, 5)


def test_parse_zone_bad():
    assert parse_zone(None) is None
    assert parse_zone("") is None
    assert parse_zone("+25:00") is None
    assert parse_zone("Nowhere/City") is None


def test_window_start_is_hour_never_minute():
    r = reading(found_net=dt(2027, 3, 5, 14, 37), precision="minute", is_window=True)
    out = window_start(r)
    assert out.found_net == dt(2027, 3, 5, 14, 0)
    assert out.precision == "hour"


def test_window_start_leaves_non_window_alone():
    r = reading(found_net=dt(2027, 3, 5, 14, 37), precision="minute")
    assert window_start(r) == r


@override_settings(
    LAUNCH_WATCH={
        "SOURCE_TYPES": {
            "acme.example": "first_party",
            "@AcmeLaunch": "first_party",
            "press.example": "second_party",
            "bad.example": "nonsense",
        }
    }
)
def test_source_type_lookup():
    assert source_type_of("https://acme.example/news/1") == "first_party"
    assert source_type_of("https://www.acme.example/news/1") == "first_party"
    assert source_type_of("https://blog.press.example/x") == "second_party"
    assert source_type_of("acmelaunch") == "first_party"
    assert source_type_of("@AcmeLaunch") == "first_party"
    assert source_type_of("https://x.com/AcmeLaunch/status/12") == "first_party"
    assert source_type_of("https://notacme.example/") == "community"
    assert source_type_of("https://bad.example/") == "community"


def test_unknown_source_is_community():
    assert source_type_of("https://anywhere.example/p") == "community"
    assert source_type_of("@someone") == "community"


def test_stale_hit():
    changed = dt(2027, 2, 10)
    l1 = launch(last_net_change_at=changed)
    assert is_stale(hit(published_at=changed - timedelta(hours=1)), l1)
    assert not is_stale(hit(published_at=changed), l1)
    assert not is_stale(hit(published_at=changed + timedelta(hours=1)), l1)
    assert not is_stale(hit(published_at=dt(2020, 1, 1)), launch(last_net_change_at=None))
    assert replace(l1).last_net_change_at.tzinfo is UTC


def test_normalise_url():
    a = "https://www.News.Example.com/story/?utm_source=x&id=7&fbclid=zz#top"
    b = "http://news.example.com/story?id=7"
    assert normalise_url(a) == normalise_url(b) == "news.example.com/story?id=7"
