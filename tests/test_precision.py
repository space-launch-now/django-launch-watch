import pytest
from django.test import override_settings

from launch_watch import coarser_of, host_precision, same_at_precision, truncate_net
from tests.factories import dt

HOST = {
    "LAUNCH_WATCH": {
        "PRECISION_ORDER": ["YR", "HLF", "QTR", "MON", "DAY", "HR", "MIN"],
        "PRECISION_MAP": {
            "year": "YR",
            "half": "HLF",
            "quarter": "QTR",
            "month": "MON",
            "day": "DAY",
            "hour": "HR",
            "minute": "MIN",
        },  # fmt: skip
    }
}


def test_march_vs_march_3_is_no_change():
    assert same_at_precision(dt(2027, 3, 1), dt(2027, 3, 3, 14, 5), "month", "day")
    assert same_at_precision(dt(2027, 3, 3, 14, 5), dt(2027, 3, 1), "day", "month")


def test_april_vs_march_3_is_a_change():
    assert not same_at_precision(dt(2027, 4, 1), dt(2027, 3, 3), "month", "day")


def test_day_vs_minute_compares_at_day():
    assert same_at_precision(dt(2027, 3, 3, 1), dt(2027, 3, 3, 23, 59), "day", "minute")
    assert not same_at_precision(dt(2027, 3, 4), dt(2027, 3, 3, 23, 59), "day", "minute")


def test_coarser_of():
    assert coarser_of("day", "month") == "month"
    assert coarser_of("minute", "hour") == "hour"
    assert coarser_of("quarter", "quarter") == "quarter"


def test_unknown_precision_raises():
    with pytest.raises(ValueError):
        coarser_of("week", "day")


@pytest.mark.parametrize(
    ("net", "precision", "expected"),
    [
        (dt(2027, 8, 17, 9, 41, 12), "year", dt(2027, 1, 1)),
        (dt(2027, 8, 17, 9, 41, 12), "half", dt(2027, 7, 1)),
        (dt(2027, 5, 17, 9, 41, 12), "half", dt(2027, 1, 1)),
        (dt(2027, 8, 17, 9, 41, 12), "quarter", dt(2027, 7, 1)),
        (dt(2027, 5, 17, 9, 41, 12), "quarter", dt(2027, 4, 1)),
        (dt(2027, 8, 17, 9, 41, 12), "month", dt(2027, 8, 1)),
        (dt(2027, 8, 17, 9, 41, 12), "day", dt(2027, 8, 17)),
        (dt(2027, 8, 17, 9, 41, 12), "hour", dt(2027, 8, 17, 9)),
        (dt(2027, 8, 17, 9, 41, 12), "minute", dt(2027, 8, 17, 9, 41)),
    ],
)
def test_truncate_net(net, precision, expected):
    assert truncate_net(net, precision) == expected


@override_settings(**HOST)
def test_orders_come_from_settings():
    assert coarser_of("DAY", "MON") == "MON"
    assert host_precision("quarter") == "QTR"
    assert truncate_net(dt(2027, 8, 17, 9), "QTR") == dt(2027, 7, 1)
    assert same_at_precision(dt(2027, 3, 1), dt(2027, 3, 3), "MON", "DAY")
    with pytest.raises(ValueError):
        coarser_of("day", "month")  # the identity values are not host values now


@override_settings(
    LAUNCH_WATCH={
        "PRECISION_ORDER": ["month", "day"],  # a host with fewer values
        "PRECISION_MAP": {"month": "month", "day": "day", "minute": "day"},
    }
)
def test_host_may_fold_tokens():
    assert host_precision("minute") == "day"
