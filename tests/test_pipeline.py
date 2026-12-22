"""collect and read_hits: the checks in code (plan sections 7 to 9)."""

from datetime import datetime, timedelta, timezone

import pytest

from launch_watch import FakeSource, RecordedReader
from launch_watch.models import WatchFinding
from launch_watch.services import collect, read_hits
from tests.factories import dt, hit, launch, plan_for, reading

pytestmark = pytest.mark.django_db

NOW = dt(2027, 2, 10, 12)
TEXT = "Zephyr 7 now targets March 5 from Pad Nine."
QUOTE = "now targets March 5"


def run(hits, replies, launches=None, **kw):
    reader = RecordedReader(replies)
    result = read_hits(hits, launches or [launch()], reader, NOW, **kw)
    return result, reader


def test_quote_check_drops_a_quote_not_in_the_text(on):
    h = hit(text=TEXT)
    good, _ = run([h], {h.url: reading(quote=QUOTE)})
    assert len(good.findings) == 1 and not good.drops
    WatchFinding.objects.all().delete()

    bad, _ = run([h], {h.url: reading(quote="targets April 9")})
    assert bad.findings == []
    assert [d.reason for d in bad.drops] == ["quote_not_in_text"]
    assert WatchFinding.objects.count() == 0


def test_quote_check_ignores_whitespace_and_curly_quotes(on):
    h = hit(text="Zephyr 7\n  now\ttargets   March 5, \u201cno earlier\u201d.")
    result, _ = run([h], {h.url: reading(quote='now targets March 5, "no earlier"')})
    assert len(result.findings) == 1


def test_copies_of_one_story_count_once(on):
    a = hit(url="https://news.example.com/a", text=TEXT, published_at=dt(2027, 2, 2))
    b = hit(
        url="https://syndicate.example.org/copy",
        text=TEXT,
        published_at=dt(2027, 2, 3),
        source_type="community",
    )
    source = FakeSource([b, a], kind="snapi", story_key_of=lambda h: "story-1")
    collected = collect([source], plan_for("snapi"), NOW)
    assert [h.url for h in collected.hits] == [a.url]  # the first by time
    assert [h.url for h in collected.copies[a.url]] == [b.url]

    result, reader = run(collected.hits, {a.url: reading(quote=QUOTE)}, **collected.read_kwargs())
    assert len(reader.calls) == 1
    assert WatchFinding.objects.count() == 1
    finding = result.findings[0]
    assert finding.url == a.url
    assert finding.story_key == "story-1"
    assert [(e["type"], e["url"]) for e in finding.extra_sources] == [("community", b.url)]


def test_collect_drops_a_hit_older_than_the_last_net_change(on):
    old = hit(url="https://news.example.com/old", text=TEXT, published_at=dt(2027, 1, 20))
    new = hit(url="https://news.example.com/new", text=TEXT, published_at=dt(2027, 2, 5))
    known = launch(last_net_change_at=dt(2027, 2, 1))
    source = FakeSource([old, new], kind="snapi")
    collected = collect([source], plan_for("snapi", since=dt(2027, 1, 1)), NOW, [known])
    assert [h.url for h in collected.hits] == [new.url]


def test_zone_minute_precision_converts_to_utc(on):
    h = hit(text="Zephyr 7 now targets March 5 at 14:05 EST.")
    r = reading(
        found_net=datetime(2027, 3, 5, 14, 5),
        precision="minute",
        zone="EST",
        quote="now targets March 5 at 14:05 EST",
    )
    result, _ = run([h], {h.url: r})
    assert result.findings[0].found_net == dt(2027, 3, 5, 19, 5)
    assert result.findings[0].precision == "minute"


def test_zone_missing_drops_minute_precision_but_keeps_day(on):
    h1 = hit(url="https://news.example.com/1", text="Zephyr 7 lifts off March 5 at 14:05.")
    r1 = reading(
        found_net=datetime(2027, 3, 5, 14, 5),
        precision="minute",
        zone=None,
        quote="March 5 at 14:05",
    )
    h2 = hit(url="https://news.example.com/2", text=TEXT)
    r2 = reading(found_net=datetime(2027, 3, 5), precision="day", zone=None, quote=QUOTE)
    result, _ = run([h1, h2], {h1.url: r1, h2.url: r2})
    assert [(d.hit.url, d.reason) for d in result.drops] == [(h1.url, "no_zone")]
    assert [f.found_net for f in result.findings] == [dt(2027, 3, 5)]


@pytest.mark.parametrize(
    ("found_net", "precision", "zone"),
    [
        (datetime(1, 1, 1), "minute", "UTC+2"),
        (datetime(9999, 12, 31, 23), "hour", "UTC-5"),
        (datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=2))), "minute", None),
        (datetime(9999, 12, 31, 23, tzinfo=timezone(timedelta(hours=-5))), "hour", None),
    ],
    ids=["naive-first", "naive-last", "aware-first", "aware-last"],
)
def test_a_date_out_of_range_in_utc_drops_one_hit_and_the_run_goes_on(
    on, found_net, precision, zone
):
    bad = hit(url="https://news.example.com/bad", text=TEXT)
    good = hit(url="https://news.example.com/good", text=TEXT)
    r = reading(found_net=found_net, precision=precision, zone=zone, quote=QUOTE)
    result, _ = run([bad, good], {bad.url: r, good.url: reading(quote=QUOTE)})
    assert [(d.hit.url, d.reason) for d in result.drops] == [(bad.url, "date_out_of_range")]
    assert [f.url for f in result.findings] == [good.url]
    assert list(WatchFinding.objects.values_list("url", flat=True)) == [good.url]


def test_window_becomes_its_start_at_hour_precision(on):
    h = hit(text="Zephyr 7 marine warning window opens March 5 13:40 to 17:00 UTC.")
    r = reading(
        found_net=datetime(2027, 3, 5, 13, 40),
        precision="minute",
        zone="UTC",
        quote="window opens March 5 13:40",
        is_window=True,
    )
    result, _ = run([h], {h.url: r})
    finding = result.findings[0]
    assert finding.precision == "hour"
    assert finding.found_net == dt(2027, 3, 5, 13)


def test_coarser_find_is_a_dropped_no_change_finding(on):
    h = hit(text="Zephyr 7 is planned for March.")
    r = reading(found_net=datetime(2027, 3, 1), precision="month", quote="planned for March")
    result, _ = run([h], {h.url: r}, [launch(net=dt(2027, 3, 3), net_precision="day")])
    finding = result.findings[0]
    assert finding.state == "dropped"
    assert finding.drop_reason == "no_change"
    assert finding.subject_key == "L1"
    assert finding.held_net == dt(2027, 3, 3)


def test_same_time_is_a_dropped_no_change_finding(on):
    h = hit(text=TEXT)
    result, _ = run([h], {h.url: reading(found_net=datetime(2027, 3, 3), quote=QUOTE)})
    assert result.findings[0].drop_reason == "no_change"


def test_changed_net_is_a_pending_finding(on):
    h = hit(text=TEXT)
    result, _ = run([h], {h.url: reading(quote=QUOTE)})
    finding = result.findings[0]
    assert (finding.state, finding.drop_reason) == ("pending", "")
    assert finding.held_net == dt(2027, 3, 3)
    assert finding.found_net == dt(2027, 3, 5)
    assert finding.launch_name == "Zephyr 7"
    assert finding.mode == "shadow"


def test_a_rerun_does_not_duplicate_a_finding(on):
    h = hit(text=TEXT)
    run([h], {h.url: reading(quote=QUOTE)})
    run([h], {h.url: reading(quote=QUOTE)})
    assert WatchFinding.objects.count() == 1


def test_new_launch_finding(on):
    h = hit(text="Vega Nine will debut the Orchid probe on April 12 from Pad Four.")
    r = reading(
        launch_key=None,
        is_new_launch=True,
        found_net=datetime(2027, 4, 12),
        quote="debut the Orchid probe on April 12",
    )
    result, _ = run([h], {h.url: r})
    finding = result.findings[0]
    assert finding.subject_key.startswith("new:")
    assert finding.state == "pending"
    assert finding.launch_name == ""
    assert finding.held_net is None


def test_possible_new_launch_names_the_near_miss(on):
    listed = launch(net=dt(2027, 3, 20), vehicle="Condor 2")
    h = hit(text="A Condor 2 will fly the Orchid probe on April 12.")
    r = reading(
        launch_key=None,
        is_new_launch=True,
        found_net=datetime(2027, 4, 12),
        quote="Condor 2 will fly the Orchid probe on April 12",
    )
    result, _ = run([h], {h.url: r}, [listed])
    finding = result.findings[0]
    assert finding.subject_key.startswith("new:")
    assert finding.launch_name == "Zephyr 7"
    assert finding.held_net == dt(2027, 3, 20)


def test_new_launch_that_is_a_listed_launch_becomes_a_net_finding(on):
    listed = launch(net=dt(2027, 4, 10), vehicle="Condor 2")
    h = hit(text="A Condor 2 will fly the Orchid probe on April 12.")
    r = reading(
        launch_key=None,
        is_new_launch=True,
        found_net=datetime(2027, 4, 12),
        quote="Condor 2 will fly the Orchid probe on April 12",
    )
    result, _ = run([h], {h.url: r}, [listed])
    assert result.findings[0].subject_key == "L1"


def test_unmatched_reading_is_dropped(on):
    h = hit(text=TEXT)
    result, _ = run([h], {h.url: reading(launch_key=None, quote=QUOTE)})
    assert [d.reason for d in result.drops] == ["no_match"]


def test_stale_hit_is_dropped_in_read_hits(on):
    h = hit(text=TEXT, published_at=dt(2027, 1, 15))
    result, _ = run([h], {h.url: reading(quote=QUOTE)}, [launch(last_net_change_at=dt(2027, 2, 1))])
    assert [d.reason for d in result.drops] == ["stale"]


def test_community_alone_is_a_lead_and_never_a_card_source(on):
    h = hit(text=TEXT, source_type="community", url="https://forum.example.net/p/1")
    result, _ = run([h], {h.url: reading(quote=QUOTE)})
    finding = result.findings[0]
    assert (finding.state, finding.drop_reason) == ("dropped", "community_lead")
    assert finding.source_type == "community"


def test_a_better_source_upgrades_a_community_lead(on):
    lead = hit(text=TEXT, source_type="community", url="https://forum.example.net/p/1")
    run([lead], {lead.url: reading(quote=QUOTE)})
    better = hit(text=TEXT, source_type="first_party", url="https://acme.example.com/news/1")
    result, _ = run([better], {better.url: reading(quote=QUOTE)})
    assert WatchFinding.objects.count() == 1
    finding = result.findings[0]
    assert (finding.state, finding.drop_reason) == ("pending", "")
    assert finding.url == better.url and finding.source_type == "first_party"
    assert finding.extra_sources[0]["url"] == lead.url
    assert finding.first_seen_at == NOW


def test_a_community_hit_after_a_better_source_goes_to_extra_sources(on):
    better = hit(text=TEXT, source_type="first_party", url="https://acme.example.com/news/1")
    run([better], {better.url: reading(quote=QUOTE)})
    lead = hit(text=TEXT, source_type="community", url="https://forum.example.net/p/1")
    result, _ = run([lead], {lead.url: reading(quote=QUOTE)})
    finding = result.findings[0]
    assert finding.state == "pending" and finding.url == better.url
    assert [e["url"] for e in finding.extra_sources] == [lead.url]


def test_read_hits_with_a_precision_map(on, settings):
    settings.LAUNCH_WATCH = {
        "ENABLED": True,
        "PRECISION_ORDER": ["YR", "HF", "QT", "MO", "DY", "HR", "MN"],
        "PRECISION_MAP": {
            "year": "YR", "half": "HF", "quarter": "QT", "month": "MO",
            "day": "DY", "hour": "HR", "minute": "MN",
        },
    }  # fmt: skip
    h = hit(text=TEXT)
    result, _ = run([h], {h.url: reading(quote=QUOTE)}, [launch(net_precision="DY")])
    assert result.findings[0].precision == "DY"
    assert result.findings[0].held_precision == "DY"


def _new(vehicle, payload, quote, text):
    h = hit(url=f"https://news.example.com/{abs(hash(quote))}", text=text)
    r = reading(
        launch_key=None,
        is_new_launch=True,
        found_net=datetime(2027, 4, 12),
        quote=quote,
        vehicle=vehicle,
        payload=payload,
    )
    return h, r


def test_two_new_launches_on_one_day_are_two_findings(on):
    a = _new(
        "Vega Nine",
        "Orchid",
        "Vega Nine flies Orchid on April 12",
        "Vega Nine flies Orchid on April 12.",
    )
    b = _new("Lark 3", "Tern", "Lark 3 flies Tern on April 12", "Lark 3 flies Tern on April 12.")
    result, _ = run([a[0], b[0]], {a[0].url: a[1], b[0].url: b[1]})
    assert len(result.findings) == 2
    assert len({f.subject_key for f in result.findings}) == 2


def test_two_new_launches_with_no_vehicle_or_payload_use_the_quote(on):
    a = _new(
        "",
        "",
        "debut the Orchid probe on April 12",
        "A rocket will debut the Orchid probe on April 12.",
    )
    b = _new(
        "", "", "debut the Tern probe on April 12", "Another will debut the Tern probe on April 12."
    )
    result, _ = run([a[0], b[0]], {a[0].url: a[1], b[0].url: b[1]})
    assert len(result.findings) == 2


def test_same_new_launch_from_two_stories_is_one_finding(on):
    a = _new(
        "Vega Nine",
        "Orchid",
        "Vega Nine flies Orchid on April 12",
        "Vega Nine flies Orchid on April 12.",
    )
    b = _new(
        " vega nine",
        "ORCHID",
        "Orchid rides Vega Nine on April 12",
        "Orchid rides Vega Nine on April 12.",
    )
    h2 = hit(url="https://other.example.com/x", text=b[0].text)
    result, _ = run([a[0], h2], {a[0].url: a[1], h2.url: b[1]})
    assert WatchFinding.objects.count() == 1
