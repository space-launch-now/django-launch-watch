import threading

import pytest
from django.db import IntegrityError, connection, transaction

from launch_watch.models import SourceScore, WatchFinding, WatchSpend, WatchSwitch
from tests.factories import dt

pytestmark = pytest.mark.django_db


def make(**kw) -> WatchFinding:
    base = {
        "subject_key": "L1",
        "found_net": dt(2027, 3, 5),
        "precision": "day",
        "quote": "NET March 5",
        "url": "https://news.example.com/a",
        "source_kind": "snapi",
        "source_type": "second_party",
        "first_seen_at": dt(2027, 2, 1),
    }
    base.update(kw)
    return WatchFinding.objects.create(**base)


def test_defaults():
    f = make()
    assert f.state == "pending"
    assert f.extra_sources == []
    assert f.mark is None
    assert f.card_claimed_at is None


def test_unique_subject_and_found_net():
    make()
    with pytest.raises(IntegrityError), transaction.atomic():
        make(url="https://other.example.com/b")
    make(found_net=dt(2027, 3, 6))  # another NET for the same subject is fine
    make(subject_key="L2")  # another subject with the same NET is fine
    assert WatchFinding.objects.count() == 3


def test_extra_sources_json_roundtrip():
    f = make(extra_sources=[{"type": "community", "url": "https://x.example/1"}])
    f.refresh_from_db()
    assert f.extra_sources[0]["type"] == "community"


def test_claim_card_sends_once():
    f = make()
    assert WatchFinding.objects.claim_card(f.pk, dt(2027, 2, 2)) is True
    assert WatchFinding.objects.claim_card(f.pk, dt(2027, 2, 2, 1)) is False
    f.refresh_from_db()
    assert f.card_claimed_at == dt(2027, 2, 2)


def test_claim_card_missing_id_is_false():
    assert WatchFinding.objects.claim_card(999, dt(2027, 2, 2)) is False


def test_other_tables():
    SourceScore.objects.create(source_id="news.example.com")
    WatchSpend.objects.create(source_kind="x", month=dt(2027, 2, 1).date(), cap=3000)
    WatchSwitch.objects.create(key="all", enabled=False, reason="test")
    with pytest.raises(IntegrityError), transaction.atomic():
        WatchSwitch.objects.create(key="all")


@pytest.mark.django_db(transaction=True)
def test_claim_card_two_parallel_callers_one_wins():
    f = make()
    barrier = threading.Barrier(2)
    results: list[bool] = []
    errors: list[BaseException] = []

    def worker():
        try:
            barrier.wait(timeout=10)
            results.append(WatchFinding.objects.claim_card(f.pk, dt(2027, 2, 2)))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    assert sorted(results) == [False, True]
