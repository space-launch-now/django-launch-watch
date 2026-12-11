"""Card text, the claim, the send and the retry (plan section 11)."""

import threading
import time

import pytest
from django.db import connection

from launch_watch.models import WatchFinding
from launch_watch.services import build_card, retry_card, send_due_cards
from tests.factories import dt

NOW = dt(2027, 2, 10, 12)
SEEN = dt(2027, 2, 10, 10)  # well past the 30-minute wait


def make(**kw) -> WatchFinding:
    base = {
        "subject_key": "L1",
        "found_net": dt(2027, 3, 5),
        "precision": "day",
        "held_net": dt(2027, 3, 3),
        "held_precision": "day",
        "quote": "now targets March 5",
        "url": "https://news.example.com/a",
        "source_kind": "snapi",
        "source_type": "second_party",
        "first_seen_at": SEEN,
        "launch_name": "Zephyr 7",
    }
    base.update(kw)
    return WatchFinding.objects.create(**base)


class Notifier:
    def __init__(self, fail=False, delay=0.0):
        self.cards = []
        self.fail = fail
        self.delay = delay
        self.lock = threading.Lock()

    def __call__(self, card):
        time.sleep(self.delay)
        with self.lock:
            self.cards.append(card)
        if self.fail:
            raise RuntimeError("alertmanager is down")


@pytest.mark.django_db
def test_card_text_and_labels(on):
    f = make(
        extra_sources=[
            {"type": "community", "url": "https://forum.example.net/p/1"},
            {"type": "first_party", "url": "https://acme.example.com/news/1"},
        ]
    )
    card = build_card(f)
    assert card.kind == "net_change"
    assert card.labels == {
        "alertname": "SLNLaunchWatchNetChange",
        "severity": "info",
        "launch": "L1",
        "found_net": "2027-03-05T00:00:00+00:00",
    }
    lines = card.text.splitlines()
    assert lines[-1] == "Nothing was changed."
    assert "NET we hold: 2027-03-03 (day)" in card.text
    assert "NET found: 2027-03-05 (day)" in card.text
    assert 'Quote: "now targets March 5"' in card.text
    assert card.text.index("first_party https://acme") < card.text.index("community https://forum")
    assert [e["type"] for e in card.extra_sources] == ["first_party", "community"]
    assert "@everyone" not in card.text and "@here" not in card.text


@pytest.mark.django_db
def test_new_launch_card_labels_and_possible_text(on):
    plain = build_card(make(subject_key="new:abc", launch_name=""))
    assert plain.kind == "new_launch"
    assert plain.labels["alertname"] == "SLNLaunchWatchNewLaunch"
    assert "Possible new launch" in plain.text
    assert "may be listed" not in plain.text
    near = build_card(make(subject_key="new:def", found_net=dt(2027, 4, 1)))
    assert "may be listed as Zephyr 7" in near.text


@pytest.mark.django_db
def test_long_quote_is_cut_last_and_the_card_fits_discord(on):
    f = make(quote="word " * 3000, url="https://news.example.com/" + "p" * 100)
    card = build_card(f)
    assert len(card.text) <= 4096
    assert card.text.endswith("Nothing was changed.")
    assert "NET found: 2027-03-05 (day)" in card.text
    assert f.url in card.text
    assert card.quote == f.quote  # the stored quote is whole; only the card text is cut


@pytest.mark.django_db(transaction=True)
def test_card_claim_sends_once_under_two_parallel_calls(on):
    make()
    notifier = Notifier(delay=0.2)
    barrier = threading.Barrier(2)
    sent: list[int] = []
    errors: list[BaseException] = []

    def worker():
        try:
            barrier.wait(timeout=10)
            sent.append(send_due_cards(notifier, NOW))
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
    assert len(notifier.cards) == 1
    assert sorted(sent) == [0, 1]
    finding = WatchFinding.objects.get()
    assert finding.state == "carded" and finding.carded_at == NOW


@pytest.mark.django_db
def test_notifier_failure_keeps_the_claim_and_sets_card_error(on):
    f = make()
    assert send_due_cards(Notifier(fail=True), NOW) == 0
    f.refresh_from_db()
    assert f.state == "pending"
    assert f.card_claimed_at == NOW
    assert "alertmanager is down" in f.card_error
    again = Notifier()
    assert send_due_cards(again, NOW) == 0  # the claim stays: no automatic resend
    assert again.cards == []


@pytest.mark.django_db
def test_retry_card_clears_the_error_and_sends(on):
    f = make()
    send_due_cards(Notifier(fail=True), NOW)
    notifier = Notifier()
    assert retry_card(f.pk, notifier, dt(2027, 2, 10, 13)) is True
    f.refresh_from_db()
    assert len(notifier.cards) == 1
    assert (f.state, f.card_error) == ("carded", "")
    assert f.carded_at == dt(2027, 2, 10, 13)
    with pytest.raises(ValueError):
        retry_card(f.pk, notifier, NOW)


@pytest.mark.django_db
def test_retry_card_that_fails_again_keeps_the_error(on):
    f = make()
    send_due_cards(Notifier(fail=True), NOW)
    assert retry_card(f.pk, Notifier(fail=True), NOW) is False
    f.refresh_from_db()
    assert f.state == "pending" and f.card_error and f.card_claimed_at


@pytest.mark.django_db
def test_only_pending_findings_are_sent(on):
    make(state="dropped", drop_reason="no_change")
    make(subject_key="L2", state="known")
    make(subject_key="L3", state="carded")
    notifier = Notifier()
    assert send_due_cards(notifier, NOW) == 0
    assert notifier.cards == []
