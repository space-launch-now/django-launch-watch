"""settle, mark and SourceScore, export."""

import io
import json
from datetime import timedelta

import pytest

from launch_watch import RecordedReader
from launch_watch.models import SourceScore, WatchFinding
from launch_watch.services import (
    export_findings,
    mark,
    rank_sources,
    read_hits,
    send_due_cards,
    settle,
    source_is_poor,
)
from tests.factories import dt, hit, launch, reading
from tests.test_cards import Notifier, make

pytestmark = pytest.mark.django_db

NOW = dt(2027, 2, 10, 12)
TEXT = "Zephyr 7 now targets March 5."
QUOTE = "now targets March 5"


def pending(**kw):
    kw.setdefault("source_id", "news.example.com")
    kw.setdefault("first_seen_at", NOW)
    kw.setdefault("published_at", dt(2027, 2, 9))
    return make(**kw)


def test_settle_wait_holds_the_card_until_thirty_minutes(on):
    f = pending()
    notifier = Notifier()
    assert send_due_cards(notifier, NOW + timedelta(minutes=29)) == 0
    assert send_due_cards(notifier, NOW + timedelta(minutes=30)) == 1
    f.refresh_from_db()
    assert f.state == "carded"


def test_a_late_source_joins_the_card_during_the_wait(on):
    h = hit(text=TEXT)
    read_hits([h], [launch()], RecordedReader({h.url: reading(quote=QUOTE)}), NOW)
    later = hit(
        url="https://acme.example.com/news/1",
        text=TEXT,
        source_type="first_party",
        source_kind="x",
        author="AcmeLaunch",
    )
    t = NOW + timedelta(minutes=20)
    read_hits([later], [launch()], RecordedReader({later.url: reading(quote=QUOTE)}), t)
    notifier = Notifier()
    assert send_due_cards(notifier, NOW + timedelta(minutes=31)) == 1
    card = notifier.cards[0]
    assert [e["url"] for e in card.extra_sources] == [later.url]
    assert WatchFinding.objects.count() == 1


def test_settings_wait_is_SETTLE_MIN(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True, "SETTLE_MIN": 5}
    pending()
    assert send_due_cards(Notifier(), NOW + timedelta(minutes=4)) == 0
    assert send_due_cards(Notifier(), NOW + timedelta(minutes=5)) == 1


def test_a_poor_source_does_not_count_for_the_wait(on):
    SourceScore.objects.create(source_id="news.example.com", right=2, wrong=8)
    f = pending(first_seen_at=NOW - timedelta(hours=3))
    notifier = Notifier()
    assert send_due_cards(notifier, NOW) == 0  # waited long enough, but no source counts
    f.extra_sources = [
        {
            "type": "first_party",
            "url": "https://acme.example.com/1",
            "source_id": "acme.example.com",
        }
    ]
    f.save()
    assert send_due_cards(notifier, NOW) == 1


def test_settle_marks_known_when_a_later_update_holds_the_change(on):
    f = pending(published_at=dt(2027, 2, 9))
    held = launch(last_update_at=dt(2027, 2, 9, 6))
    assert settle([held], NOW) == 1
    f.refresh_from_db()
    assert f.state == "known"
    assert send_due_cards(Notifier(), NOW + timedelta(hours=1)) == 0


def test_settle_marks_known_when_a_net_change_holds_it(on):
    f = pending(published_at=dt(2027, 2, 9))
    assert settle([launch(last_net_change_at=dt(2027, 2, 10, 1))], NOW) == 1
    f.refresh_from_db()
    assert f.state == "known"


def test_settle_marks_known_when_the_host_net_already_matches(on):
    f = pending()
    assert settle([launch(net=dt(2027, 3, 5))], NOW) == 1
    f.refresh_from_db()
    assert f.state == "known"


def test_settle_keeps_a_finding_that_the_host_does_not_hold(on):
    f = pending(published_at=dt(2027, 2, 9))
    older = launch(last_net_change_at=dt(2027, 1, 1), last_update_at=dt(2027, 2, 1))
    assert settle([older], NOW) == 0
    f.refresh_from_db()
    assert f.state == "pending"


def test_settle_marks_a_new_launch_known_once_the_host_lists_it(on):
    f = pending(subject_key="new:abc", found_net=dt(2027, 4, 12), launch_name="")
    f.quote = "A Condor 2 will fly the Orchid probe on April 12"
    f.save()
    listed = launch(net=dt(2027, 4, 11), vehicle="Condor 2")
    assert settle([listed], NOW) == 1


def test_settle_does_not_touch_system_cards(on):
    f = WatchFinding.objects.create(
        subject_key="cap:x:2027-02", found_net=dt(2027, 2, 1), precision="month", quote="cap",
        url="", source_kind="x", source_type="system", first_seen_at=NOW,
    )  # fmt: skip
    assert settle([launch(last_update_at=dt(2027, 12, 1))], NOW) == 0
    f.refresh_from_db()
    assert f.state == "pending"


def test_mark_counts_and_is_idempotent(on):
    f = pending()
    mark(f.pk, "right", "caleb", NOW)
    score = SourceScore.objects.get(source_id="news.example.com")
    assert (score.right, score.wrong, score.known) == (1, 0, 0)
    mark(f.pk, "right", "caleb", NOW + timedelta(hours=1))
    score.refresh_from_db()
    assert score.right == 1
    f.refresh_from_db()
    assert (f.mark, f.marked_by, f.marked_at) == ("right", "caleb", NOW)


def test_mark_changed_takes_the_old_count_off(on):
    f = pending()
    mark(f.pk, "right", "caleb", NOW)
    mark(f.pk, "wrong", "caleb", NOW)
    score = SourceScore.objects.get(source_id="news.example.com")
    assert (score.right, score.wrong, score.known) == (0, 1, 0)
    mark(f.pk, "known", "caleb", NOW)
    score.refresh_from_db()
    assert (score.right, score.wrong, score.known) == (0, 0, 1)
    mark(f.pk, None, "caleb", NOW)
    score.refresh_from_db()
    assert (score.right, score.wrong, score.known) == (0, 0, 0)
    with pytest.raises(ValueError):
        mark(f.pk, "maybe", "caleb", NOW)


def test_a_source_under_half_right_after_ten_marks_sorts_last(on):
    SourceScore.objects.create(source_id="bad.example.com", right=4, wrong=6)
    SourceScore.objects.create(source_id="good.example.com", right=9, wrong=1)
    SourceScore.objects.create(source_id="few.example.com", right=0, wrong=3)  # under 10 marks
    assert source_is_poor("bad.example.com")
    assert not source_is_poor("few.example.com")
    assert not source_is_poor("nobody.example.com")
    ranked = rank_sources(["bad.example.com", "few.example.com", "good.example.com", "new.example"])
    assert ranked[0] == "good.example.com" and ranked[-1] == "bad.example.com"
    assert rank_sources()[-1] == "bad.example.com"


def test_export_writes_one_json_object_per_finding(on):
    a = pending()
    pending(subject_key="L2", first_seen_at=dt(2027, 1, 1))
    mark(a.pk, "right", "caleb", NOW)
    out = io.StringIO()
    count = export_findings(dt(2027, 2, 1), out)
    lines = out.getvalue().splitlines()
    assert count == 1 and len(lines) == 1
    row = json.loads(lines[0])
    assert row["subject_key"] == "L1"
    assert row["quote"] == "now targets March 5"
    assert row["found_net"] == "2027-03-05T00:00:00+00:00"
    assert row["mark"] == "right" and row["kind"] == "net_change"
    assert not {"text", "body", "content"} & set(row)
    out_all = io.StringIO()
    assert export_findings(dt(2020, 1, 1), out_all) == 2
