import pytest
from django.test import override_settings

from launch_watch import compare
from tests.factories import dt, launch, reading
from tests.test_precision import HOST

HELD = launch(net=dt(2027, 3, 3), net_precision="day")


def test_changed():
    assert compare(reading(found_net=dt(2027, 3, 5), precision="day"), HELD) == "changed"


def test_same():
    assert compare(reading(found_net=dt(2027, 3, 3), precision="day"), HELD) == "same"


def test_finer_find_that_agrees_is_same():
    r = reading(found_net=dt(2027, 3, 3, 14, 5), precision="minute", zone="UTC")
    assert compare(r, HELD) == "same"


def test_finer_find_on_another_day_is_changed():
    r = reading(found_net=dt(2027, 3, 4, 0, 5), precision="minute", zone="UTC")
    assert compare(r, HELD) == "changed"


def test_coarser_and_consistent():
    r = reading(found_net=dt(2027, 3, 1), precision="month")
    assert compare(r, HELD) == "coarser"


def test_coarser_but_inconsistent_is_changed():
    assert compare(reading(found_net=dt(2027, 4, 1), precision="month"), HELD) == "changed"
    assert compare(reading(found_net=dt(2027, 7, 1), precision="quarter"), HELD) == "changed"


def test_coarser_quarter_consistent():
    assert compare(reading(found_net=dt(2027, 1, 1), precision="quarter"), HELD) == "coarser"


def test_new_launch():
    assert compare(reading(launch_key=None, is_new_launch=True), HELD) == "new"
    assert compare(reading(is_new_launch=True), HELD) == "new"
    assert compare(reading(), None) == "new"


def test_naive_reading_converted_with_zone():
    r = reading(found_net=dt(2027, 3, 2, 23, 0).replace(tzinfo=None), precision="hour", zone="EST")
    # 23:00 EST on March 2 is 04:00 UTC on March 3: same day as held.
    assert compare(r, HELD) == "same"


def test_naive_reading_without_zone_at_minute_raises():
    r = reading(found_net=dt(2027, 3, 3, 1).replace(tzinfo=None), precision="minute", zone=None)
    with pytest.raises(ValueError):
        compare(r, HELD)


def test_missing_found_net_raises():
    with pytest.raises(ValueError):
        compare(reading(found_net=None), HELD)


@pytest.mark.django_db
def test_works_on_a_finding():
    from launch_watch.models import WatchFinding

    f = WatchFinding(subject_key="L1", found_net=dt(2027, 3, 1), precision="month")
    assert compare(f, HELD) == "coarser"
    f = WatchFinding(subject_key="new:abc", found_net=dt(2027, 3, 1), precision="month")
    assert compare(f, HELD) == "new"


@override_settings(**HOST)
def test_host_precision_values():
    held = launch(net=dt(2027, 3, 3), net_precision="DAY")
    assert compare(reading(found_net=dt(2027, 3, 1), precision="month"), held) == "coarser"
    assert compare(reading(found_net=dt(2027, 3, 5), precision="day"), held) == "changed"
