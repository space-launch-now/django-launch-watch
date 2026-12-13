from datetime import timedelta

from launch_watch import candidates_for, match_existing_vehicle
from tests.factories import dt, hit, launch, reading


def test_alias_candidate_case_insensitive_word_boundary():
    a = launch(key="A", name="Zephyr 7", aliases=["Orion Relay A"])
    b = launch(key="B", name="Quasar 1", aliases=["Quasar"])
    h = hit(text="the orion relay a satellite and Zephyr 7 are ready")
    assert {x.key for x in candidates_for(h, [a, b])} == {"A"}
    assert candidates_for(hit(text="Zephyr 70 is unrelated"), [a]) == []
    assert candidates_for(hit(text="no names"), [a, b]) == []


def test_nearest_three_by_net():
    pub = dt(2027, 2, 1)
    ls = [
        launch(key=str(i), name=f"Mission {i}", aliases=[], net=pub + timedelta(days=d))
        for i, d in enumerate([40, 3, 90, 10, 20])
    ]
    text = " ".join(f"Mission {i}" for i in range(5))
    got = candidates_for(hit(text=text, published_at=pub), ls)
    assert [x.key for x in got] == ["1", "3", "4"]  # 3, 10, 20 days
    assert len(candidates_for(hit(text=text, published_at=pub), ls, n=2)) == 2


def test_snapi_hint_adds_launch_but_does_not_outrank():
    pub = dt(2027, 2, 1)
    near = launch(key="near", name="Near One", aliases=[], net=pub + timedelta(days=2))
    far = launch(key="far", name="Far One", aliases=[], net=pub + timedelta(days=200))
    h = hit(text="Near One news", published_at=pub, hints={"launch_ids": ["far"]})
    got = candidates_for(h, [near, far])
    assert [x.key for x in got] == ["near", "far"]


def test_hint_only_for_unknown_key_is_ignored():
    h = hit(text="nothing", hints={"launch_ids": ["ghost"]})
    assert candidates_for(h, [launch()]) == []


def test_new_launch_when_nothing_fits():
    ls = [launch(vehicle="Condor 2", net=dt(2027, 3, 3))]
    r = reading(launch_key=None, is_new_launch=True, found_net=dt(2027, 9, 1),
                quote="Heron 9 will carry Sky Probe on September 1")  # fmt: skip
    res = match_existing_vehicle(r, ls)
    assert res.result == "new_launch"
    assert res.launch is None


def test_listed_under_another_name_by_alias():
    ls = [launch(key="L1", name="Zephyr 7", aliases=["Orion Relay A"], net=dt(2027, 3, 3))]
    r = reading(launch_key=None, is_new_launch=True, found_net=dt(2027, 6, 1),
                quote="Orion Relay A launches in June")  # fmt: skip
    res = match_existing_vehicle(r, ls)
    assert res.result == "net"
    assert res.launch.key == "L1"
    assert res.reading.launch_key == "L1"
    assert res.reading.is_new_launch is False


def test_same_vehicle_within_seven_days_is_net_reading():
    ls = [launch(key="L1", vehicle="Condor 2", net=dt(2027, 3, 3))]
    r = reading(launch_key=None, is_new_launch=True, found_net=dt(2027, 3, 9),
                quote="A Condor 2 flies March 9 with Sky Probe")  # fmt: skip
    res = match_existing_vehicle(r, ls)
    assert res.result == "net"
    assert res.reading.launch_key == "L1"


def test_same_vehicle_far_off_is_possible_new_launch():
    ls = [launch(key="L1", name="Zephyr 7", vehicle="Condor 2", net=dt(2027, 3, 3))]
    r = reading(launch_key=None, is_new_launch=True, found_net=dt(2027, 3, 20),
                quote="A Condor 2 flies March 20 with Sky Probe")  # fmt: skip
    res = match_existing_vehicle(r, ls)
    assert res.result == "possible_new_launch"
    assert res.listed_name == "Zephyr 7"
    assert res.reading.is_new_launch is True


def test_same_vehicle_beyond_thirty_days_is_new():
    ls = [launch(vehicle="Condor 2", net=dt(2027, 3, 3))]
    r = reading(launch_key=None, is_new_launch=True, found_net=dt(2027, 6, 20),
                quote="A Condor 2 flies June 20")  # fmt: skip
    assert match_existing_vehicle(r, ls).result == "new_launch"


def test_text_argument_is_searched_too():
    ls = [launch(key="L1", vehicle="Condor 2", net=dt(2027, 3, 3))]
    r = reading(launch_key=None, is_new_launch=True, found_net=dt(2027, 3, 4),
                quote="flies March 4")  # fmt: skip
    assert match_existing_vehicle(r, ls).result == "new_launch"
    assert match_existing_vehicle(r, ls, text="The Condor 2 rocket").result == "net"
