"""plan_fetches: cadence by distance to NET, grouping, and the order of drops at the cap."""

from datetime import timedelta

import pytest

from launch_watch.models import WatchRun
from launch_watch.planning import HUNT_QUERIES
from launch_watch.services import collect, plan_fetches
from tests.factories import CountingSource, dt, launch

pytestmark = pytest.mark.django_db

NOW = dt(2027, 2, 10, 12)


def at(days, **kw):
    return launch(net=NOW + timedelta(days=days), **kw)


FOUR = [
    at(2, key="A", provider="Alpha Space"),
    at(20, key="B", provider="Bravo Rockets"),
    at(60, key="C", provider="Charlie Lift"),
    at(200, key="D", provider="Delta Orbital"),
]


def queries(plans):
    return plans["search"].queries["search"]


def test_one_search_query_per_provider_not_per_launch(on):
    many = [at(d, key=f"K{d}", provider="Alpha Space") for d in (1, 2, 3, 4)]
    plans = plan_fetches(many, NOW)
    assert len(queries(plans)) == 1 + len(HUNT_QUERIES)
    assert "Alpha Space" in queries(plans)[0]
    assert plans["search"].buckets == ("within_7d", "hunt")


def test_every_source_is_due_on_the_first_run(on):
    plans = plan_fetches(FOUR, NOW)
    assert set(plans) == {"snapi", "x", "bluesky", "search"}
    assert plans["snapi"].buckets == ("within_7d", "within_30d", "within_90d", "beyond")
    assert len(queries(plans)) == 4 + len(HUNT_QUERIES)


def test_cadence_by_distance_after_a_run(on):
    source = CountingSource([], kind="snapi")
    collect([source], plan_fetches(FOUR, NOW), NOW)
    assert WatchRun.objects.filter(source_kind="snapi").count() == 4
    assert plan_fetches(FOUR, NOW + timedelta(hours=1)).get("snapi") is None
    plan = plan_fetches(FOUR, NOW + timedelta(hours=7))  # inside 7 days: 4 a day
    assert plan["snapi"].buckets == ("within_7d",)
    assert plan["snapi"].since == NOW
    plan = plan_fetches(FOUR, NOW + timedelta(days=1, hours=1))  # 8 to 30 days: daily
    assert plan["snapi"].buckets == ("within_7d", "within_30d")
    plan = plan_fetches(FOUR, NOW + timedelta(days=8))  # 31 to 90 days: weekly
    assert "within_90d" in plan["snapi"].buckets and "beyond" not in plan["snapi"].buckets
    plan = plan_fetches(FOUR, NOW + timedelta(days=31))  # beyond 90 days: monthly
    assert "beyond" in plan["snapi"].buckets


@pytest.mark.parametrize(
    ("cap", "kept"),
    [
        (6, ["Alpha", "Bravo", "Charlie", "Delta", *HUNT_QUERIES]),
        (4, ["Alpha", "Bravo", "Charlie", "Delta"]),  # new-launch hunts go first
        (3, ["Alpha", "Bravo", "Charlie"]),  # then beyond 90 days
        (2, ["Alpha", "Bravo"]),  # then 31 to 90 days
        (1, ["Alpha"]),  # inside 30 days is kept as far as the cap allows
    ],
)
def test_drop_order_at_the_search_cap(settings, cap, kept):
    settings.LAUNCH_WATCH = {"ENABLED": True, "SEARCH_CAP": cap}
    plans = plan_fetches(FOUR, NOW)
    got = queries(plans)
    assert len(got) == len(kept)
    for query, want in zip(got, kept, strict=True):
        assert want in query


def test_partial_bucket_is_not_stamped_as_run(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True, "SEARCH_CAP": 3}
    plans = plan_fetches(FOUR, NOW)
    assert plans["search"].buckets == ("within_7d", "within_30d", "within_90d")
    source = CountingSource([], kind="search", counter="searches_used", per_fetch=0)
    collect([source], plans, NOW)
    assert not WatchRun.objects.filter(source_kind="search", bucket="beyond").exists()
