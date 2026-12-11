"""Spend caps and off switches (plan section 10, decision d, section 13)."""

from datetime import timedelta

import pytest

from launch_watch.models import WatchFinding, WatchSpend, WatchSwitch
from launch_watch.services import (
    charge,
    collect,
    disable,
    enable,
    plan_fetches,
    read_hits,
    remaining,
    send_due_cards,
    source_enabled,
)
from tests.factories import (
    BlockedSource,
    CostReader,
    CountingSource,
    dt,
    hit,
    launch,
    plan_for,
    reading,
)
from tests.test_cards import Notifier

pytestmark = pytest.mark.django_db

NOW = dt(2027, 2, 10, 12)


def cap_cards(kind=None):
    qs = WatchFinding.objects.filter(subject_key__startswith="cap:")
    return qs.filter(source_kind=kind) if kind else qs


def test_x_read_cap_stops_the_source_with_one_cap_card(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True, "X_READ_CAP": 10}
    source = CountingSource([hit(source_kind="x")], kind="x", counter="reads_used", per_fetch=10)
    first = collect([source], plan_for("x"), NOW)
    assert len(first.hits) == 1
    assert remaining("x", NOW) == 0
    for _ in range(3):
        again = collect([source], plan_for("x"), NOW)
        assert again.skipped == {"x": "capped"}
    assert len(source.calls) == 1  # never called after the cap
    assert cap_cards("x").count() == 1

    notifier = Notifier()
    assert send_due_cards(notifier, NOW) == 1
    card = notifier.cards[0]
    assert card.kind == "cap" and card.labels["alertname"] == "SLNLaunchWatchCap"
    assert "x" in card.text and "10 of 10" in card.text
    assert send_due_cards(notifier, NOW) == 0
    # A new month starts again with a full budget and its own card.
    assert remaining("x", NOW + timedelta(days=30)) == 10


def test_search_cap_stops_the_source_with_one_cap_card(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True, "SEARCH_CAP": 3}
    source = CountingSource([], kind="search", counter="searches_used", per_fetch=3)
    collect([source], plan_for("search"), NOW)
    assert collect([source], plan_for("search"), NOW).skipped == {"search": "capped"}
    assert len(source.calls) == 1
    assert cap_cards("search").count() == 1
    assert plan_fetches([launch(net=NOW + timedelta(days=2))], NOW).get("search") is None
    assert cap_cards("search").count() == 1
    notifier = Notifier()
    send_due_cards(notifier, NOW)
    assert [c.kind for c in notifier.cards] == ["cap"]


def test_model_dollar_cap_stops_reading_with_one_cap_card(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True, "MODEL_CAP_USD": 0.05}
    hits = [
        hit(url=f"https://news.example.com/{i}", text="Zephyr 7 now targets March 5.")
        for i in range(3)
    ]
    replies = {h.url: reading(quote="now targets March 5") for h in hits}
    # 1,000,000 tokens in at $0.10 per million is $0.10 a read: one read spends the cap.
    reader = CostReader(replies, tokens_in=1_000_000)
    result = read_hits(hits, [launch()], reader, NOW)
    assert len(reader.calls) == 1
    assert len(result.findings) == 1
    assert [d.reason for d in result.drops] == ["model_cap", "model_cap"]
    read_hits(hits, [launch()], reader, NOW)
    assert len(reader.calls) == 1
    assert cap_cards("model").count() == 1
    assert WatchSpend.objects.get(source_kind="model").units == pytest.approx(0.10)


def test_enabled_false_stops_everything(settings):
    settings.LAUNCH_WATCH = {"ENABLED": False}
    soon = launch(net=NOW + timedelta(days=2))
    assert plan_fetches([soon], NOW) == {}
    source = CountingSource([hit()], kind="snapi")
    assert collect([source], plan_for("snapi"), NOW).hits == []
    assert source.calls == []
    reader = CostReader({})
    assert read_hits([hit()], [launch()], reader, NOW).findings == []
    assert reader.calls == []
    WatchFinding.objects.create(
        subject_key="L1", found_net=dt(2027, 3, 5), precision="day", quote="q",
        url="https://a.example.com/1", source_kind="snapi", source_type="first_party",
        source_id="a.example.com", first_seen_at=dt(2027, 2, 1),
    )  # fmt: skip
    notifier = Notifier()
    assert send_due_cards(notifier, NOW) == 0
    assert notifier.cards == []


def test_switch_per_source(on):
    soon = launch(net=NOW + timedelta(days=2))
    assert set(plan_fetches([soon], NOW)) == {"snapi", "x", "bluesky", "search"}
    disable("x", "test", "caleb", NOW)
    assert not source_enabled("x", NOW) and source_enabled("snapi", NOW)
    assert "x" not in plan_fetches([soon], NOW)
    source = CountingSource([hit()], kind="x")
    out = collect([source], plan_for("x"), NOW)
    assert out.skipped == {"x": "off"} and source.calls == []
    enable("x", NOW)
    assert "x" in plan_fetches([soon], NOW)


def test_all_switch_stops_every_source(on):
    soon = launch(net=NOW + timedelta(days=2))
    disable("all", "test", "caleb", NOW)
    assert plan_fetches([soon], NOW) == {}
    source = CountingSource([hit()], kind="snapi")
    assert collect([source], plan_for("snapi"), NOW).hits == []
    assert source.calls == []
    assert read_hits([hit()], [launch()], CostReader({}), NOW).findings == []
    enable("all", NOW)
    assert collect([source], plan_for("snapi"), NOW).hits != []


def test_block_switches_the_source_off_for_six_hours_with_one_card(on):
    source = BlockedSource([], kind="x")
    out = collect([source], plan_for("x"), NOW)
    assert out.skipped == {"x": "blocked"}
    assert len(source.calls) == 1  # no retry
    switch = WatchSwitch.objects.get(key="x")
    assert switch.enabled is False and switch.until == NOW + timedelta(hours=6)
    assert "blocked" in switch.reason

    again = collect([source], plan_for("x"), NOW + timedelta(hours=1))
    assert again.skipped == {"x": "off"}
    assert len(source.calls) == 1
    assert WatchFinding.objects.filter(subject_key__startswith="off:").count() == 1

    notifier = Notifier()
    assert send_due_cards(notifier, NOW + timedelta(hours=1)) == 1
    assert notifier.cards[0].kind == "source_off"
    assert notifier.cards[0].labels["alertname"] == "SLNLaunchWatchSource"
    assert "does not retry" in notifier.cards[0].text

    assert not source_enabled("x", NOW + timedelta(hours=5, minutes=59))
    assert source_enabled("x", NOW + timedelta(hours=6, minutes=1))


def test_charge_returns_what_is_left(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True, "SEARCH_CAP": 5}
    assert charge("search", 2, NOW) == 3
    assert charge("search", 2, NOW) == 1
    assert cap_cards().count() == 0
    assert charge("search", 1, NOW) == 0
    assert cap_cards().count() == 1
    assert remaining("snapi", NOW) == float("inf")


# ---- the cap is hard for the real sources ---------------------------------------------


def test_real_x_source_never_passes_the_cap(settings):
    from launch_watch import FetchPlan, XSource
    from tests.stub import load, make_session

    settings.LAUNCH_WATCH = {"ENABLED": True, "X_READ_CAP": 3000}
    charge("x", 2950, NOW)
    session, adapter = make_session()
    adapter.queue(load("x_user"))
    adapter.queue(load("x_tweets"))  # 4 posts
    source = XSource("t", session)
    one = {"x": FetchPlan(since=dt(2020, 1, 1), queries={"x": ["acme"]})}
    collect([source], one, NOW)
    assert int(adapter.query(1)["max_results"]) == 50  # the page is the budget, not 100
    assert source.reads_used == 4
    assert remaining("x", NOW) == 46

    # 2,998 used: 2 left, under the API minimum of 5, so no request at all.
    charge("x", 2998 - 2954, NOW)
    assert remaining("x", NOW) == 2
    session, adapter = make_session()
    source = XSource("t", session)
    collect([source], one, NOW)
    assert adapter.requests == [] and source.reads_used == 0
    assert used_total("x") == 2998


def test_real_x_source_with_no_budget_makes_no_request_and_one_cap_card(settings):
    from launch_watch import XSource
    from tests.stub import make_session

    settings.LAUNCH_WATCH = {"ENABLED": True, "X_READ_CAP": 3000}
    charge("x", 3000, NOW)
    session, adapter = make_session()
    source = XSource("t", session)
    for _ in range(2):
        assert collect([source], plan_for("x"), NOW).skipped == {"x": "capped"}
    assert adapter.requests == []
    assert cap_cards("x").count() == 1


def test_real_tavily_source_stops_at_the_remaining_searches(settings):
    from launch_watch import FetchPlan, TavilySource
    from tests.stub import load, make_session

    settings.LAUNCH_WATCH = {"ENABLED": True, "SEARCH_CAP": 10}
    charge("search", 8, NOW)
    session, adapter = make_session()
    adapter.queue(load("tavily_results"))
    adapter.queue(load("tavily_results"))
    source = TavilySource("k", session)
    plans = {"search": FetchPlan(since=dt(2020, 1, 1), queries={"search": ["a", "b", "c", "d"]})}
    collect([source], plans, NOW)
    assert len(adapter.requests) == 2 and source.searches_used == 2
    assert remaining("search", NOW) == 0
    assert cap_cards("search").count() == 1
    adapter.queue(load("tavily_results"))
    assert collect([source], plans, NOW).skipped == {"search": "capped"}
    assert len(adapter.requests) == 2


def used_total(kind):
    return WatchSpend.objects.get(source_kind=kind).units
