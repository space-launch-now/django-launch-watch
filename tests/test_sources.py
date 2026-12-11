import pytest
import requests

from launch_watch import (
    BlueskySource,
    FakeSource,
    FetchPlan,
    Hit,
    SnapiSource,
    SourceBlocked,
    TavilySource,
    XSource,
)
from tests.factories import dt
from tests.stub import load, make_session

SINCE = dt(2026, 12, 1)


def plan(**queries):
    return FetchPlan(since=SINCE, queries=queries)


# ---- SNAPI --------------------------------------------------------------------------


def test_snapi_parses_filters_and_follows_next():
    session, adapter = make_session()
    adapter.queue(load("snapi_page1"))
    adapter.queue(load("snapi_page2"))
    source = SnapiSource(session)
    hits = source.fetch(SINCE, plan())
    assert len(adapter.requests) == 2
    assert adapter.query(0)["limit"] == "25"
    assert adapter.query(0)["published_at_gte"].startswith("2026-12-01")
    assert adapter.query(1)["offset"] == "25"
    assert [h.published_at for h in hits] == [dt(2026, 12, 8, 10), dt(2026, 12, 8, 12, 30)]
    first = hits[0]
    assert first.source_kind == "snapi"
    assert first.source_type == "community"
    assert "March 5" in first.text and "Zephyr 7" in first.text
    assert first.hints["launch_ids"] == ["11111111-aaaa-bbbb-cccc-000000000001"]
    assert hits[1].hints["launch_ids"] == []


def test_snapi_max_pages_stops():
    session, adapter = make_session()
    adapter.queue(load("snapi_page1"))
    hits = SnapiSource(session, max_pages=1).fetch(SINCE, plan())
    assert len(adapter.requests) == 1
    assert len(hits) == 1


def test_snapi_syndicated_copies_share_a_story_key():
    session, adapter = make_session()
    adapter.queue(load("snapi_page1"))
    adapter.queue(load("snapi_page2"))
    source = SnapiSource(session)
    a, b = source.fetch(SINCE, plan())
    assert source.story_key_of(a) == source.story_key_of(b)
    assert source.story_key_of(a).startswith("t:")


def test_snapi_key_without_title_is_the_normalised_url():
    source = SnapiSource(make_session()[0])
    hit = Hit("https://www.a.test/x/?utm_x=1", "snapi", "community", SINCE, "t", "")
    assert source.story_key_of(hit) == "a.test/x"


@pytest.mark.parametrize("status", [403, 429, 401])
def test_snapi_block_ends_the_step(status):
    session, adapter = make_session()
    adapter.queue({"detail": "no"}, status=status)
    adapter.queue(load("snapi_page1"))  # must never be used
    with pytest.raises(SourceBlocked) as err:
        SnapiSource(session).fetch(SINCE, plan())
    assert err.value.status == status
    assert len(adapter.requests) == 1


def test_captcha_page_is_a_block():
    session, adapter = make_session()
    adapter.queue(b"<html>Please solve the CAPTCHA</html>")
    with pytest.raises(SourceBlocked):
        SnapiSource(session).fetch(SINCE, plan())
    assert len(adapter.requests) == 1


def test_requests_carry_no_cookie_proxy_or_extra_auth():
    session, adapter = make_session()
    adapter.queue(load("snapi_page1"))
    adapter.queue(load("snapi_page2"))
    SnapiSource(session).fetch(SINCE, plan())
    for request in adapter.requests:
        assert request.headers["User-Agent"] == "django-launch-watch"
        assert "Cookie" not in request.headers
        assert "Authorization" not in request.headers
        assert "Proxy-Authorization" not in request.headers


def test_network_error_is_not_a_block():
    from launch_watch import SourceError

    session, adapter = make_session()
    adapter.queue(b"nope", status=500)
    with pytest.raises(SourceError):
        SnapiSource(session).fetch(SINCE, plan())


# ---- X ------------------------------------------------------------------------------


def x_session(*tweets_bodies):
    session, adapter = make_session()
    for body in tweets_bodies:
        adapter.queue(load("x_user"))
        adapter.queue(body)
    return session, adapter


def test_x_parses_filters_and_counts_reads():
    session, adapter = x_session(load("x_tweets"))
    source = XSource("tok123", session, max_reads=50)
    hits = source.fetch(SINCE, plan(x=["acmelaunch"]))
    assert adapter.path(0) == "/2/users/by/username/acmelaunch"
    assert adapter.path(1) == "/2/users/5550001/tweets"
    assert adapter.query(1)["tweet.fields"] == "created_at,referenced_tweets"
    assert adapter.query(1)["start_time"] == "2026-12-01T00:00:00Z"
    assert int(adapter.query(1)["max_results"]) == 50
    assert [h.url for h in hits] == [
        "https://x.com/acmelaunch/status/2001",
        "https://x.com/acmelaunch/status/2002",
        "https://x.com/acmelaunch/status/2003",
    ]
    assert source.reads_used == 4  # every post read is billed, even the one filtered out
    assert all(h.source_kind == "x" for h in hits)


def test_x_retweet_quote_and_original_collapse():
    session, _ = x_session(load("x_tweets"))
    source = XSource("tok", session, max_reads=100)
    own, retweet, quote = source.fetch(SINCE, plan(x=["acmelaunch"]))
    assert source.story_key_of(retweet) == source.story_key_of(quote) == "x:1900"
    assert source.story_key_of(own) == "x:2001"


def test_x_sends_only_the_bearer_token():
    session, adapter = x_session(load("x_tweets"))
    XSource("tok123", session, max_reads=100).fetch(SINCE, plan(x=["acmelaunch"]))
    for request in adapter.requests:
        assert request.headers["Authorization"] == "Bearer tok123"
        assert "Cookie" not in request.headers
        assert request.headers["User-Agent"] == "django-launch-watch"


def test_x_read_cap_limits_page_and_stops():
    session, adapter = x_session(load("x_tweets"))
    source = XSource("t", session, max_reads=7)
    source.fetch(SINCE, plan(x=["a", "b"]))
    assert int(adapter.query(1)["max_results"]) == 7
    assert source.reads_used == 4
    # 3 reads are left, below the API minimum of 5: no second account is read.
    assert len(adapter.requests) == 2


def test_x_default_accounts_from_conf():
    from launch_watch import conf

    session, adapter = make_session()
    source = XSource("t", session, max_reads=4)  # under the minimum page: nothing is read
    assert source.fetch(SINCE, plan()) == []
    assert adapter.requests == []
    assert len(conf.get("X_ACCOUNTS")) == 6


@pytest.mark.parametrize("status", [429, 403])
def test_x_block_ends_the_step(status):
    session, adapter = make_session()
    adapter.queue({"title": "Too Many Requests"}, status=status)
    adapter.queue(load("x_user"))
    source = XSource("t", session, max_reads=100)
    with pytest.raises(SourceBlocked):
        source.fetch(SINCE, plan(x=["a", "b"]))
    assert len(adapter.requests) == 1
    assert source.reads_used == 0


# ---- Bluesky ------------------------------------------------------------------------


def test_bluesky_parses_urls_and_filters():
    session, adapter = make_session()
    adapter.queue(load("bluesky_feed"))
    source = BlueskySource(session)
    hits = source.fetch(SINCE, plan(bluesky=["example-news.test"]))
    assert adapter.host() == "public.api.bsky.app"
    assert adapter.query() == {"actor": "example-news.test", "limit": "25"}
    assert [h.url for h in hits] == [
        "https://bsky.app/profile/example-news.test/post/3kfirst",
        "https://bsky.app/profile/acme-launch.test/post/3koriginal",
        "https://bsky.app/profile/example-news.test/post/3kquote",
    ]
    assert hits[0].text.startswith("Zephyr 7")
    assert all("Authorization" not in r.headers for r in adapter.requests)


def test_bluesky_repost_and_quote_key_to_the_original():
    session, adapter = make_session()
    adapter.queue(load("bluesky_feed"))
    source = BlueskySource(session)
    first, original, quote = source.fetch(SINCE, plan(bluesky=["example-news.test"]))
    assert source.story_key_of(original) == source.story_key_of(quote)
    assert source.story_key_of(first) != source.story_key_of(original)


def test_bluesky_default_handles_and_block():
    session, adapter = make_session()
    adapter.queue({}, status=429)
    adapter.queue(load("bluesky_feed"))
    with pytest.raises(SourceBlocked):
        BlueskySource(session).fetch(SINCE, plan())
    assert len(adapter.requests) == 1
    assert adapter.query()["actor"] == "spaceflightnow.com"


# ---- Tavily -------------------------------------------------------------------------


def test_tavily_parses_counts_and_keys():
    session, adapter = make_session()
    adapter.queue(load("tavily_results"))
    source = TavilySource("key-1", session)
    hits = source.fetch(SINCE, plan(search=["Zephyr 7 launch date"]))
    request = adapter.requests[0]
    assert request.method == "POST"
    assert request.headers["Authorization"] == "Bearer key-1"
    assert "Cookie" not in request.headers
    import json

    body = json.loads(request.body)
    assert body["max_results"] == 5 and body["search_depth"] == "basic"
    assert body["query"] == "Zephyr 7 launch date"
    assert source.searches_used == 1
    assert len(hits) == 2  # the stale and the undated results are dropped
    assert all(h.source_kind == "search" for h in hits)
    assert source.story_key_of(hits[0]) == source.story_key_of(hits[1])


def test_tavily_key_without_title_strips_tracking():
    source = TavilySource("k", make_session()[0])
    hit = Hit("https://www.o.test/p/?utm_a=1&fbclid=z", "search", "community", SINCE, "t", "")
    assert source.story_key_of(hit) == "o.test/p"


def test_tavily_counts_every_query_and_block_ends_it():
    session, adapter = make_session()
    adapter.queue(load("tavily_results"))
    adapter.queue({}, status=429)
    adapter.queue(load("tavily_results"))
    source = TavilySource("k", session)
    with pytest.raises(SourceBlocked):
        source.fetch(SINCE, plan(search=["a", "b", "c"]))
    assert len(adapter.requests) == 2
    assert source.searches_used == 2


def test_tavily_without_queries_makes_no_call():
    session, adapter = make_session()
    assert TavilySource("k", session).fetch(SINCE, plan()) == []
    assert adapter.requests == []


def test_default_session_is_a_new_one():
    assert isinstance(SnapiSource().session, requests.Session)


# ---- FakeSource ---------------------------------------------------------------------


def test_fake_source_filters_and_keys():
    old = Hit("https://a.test/1", "fake", "community", dt(2026, 11, 1), "x", "")
    new = Hit("https://www.a.test/2/", "fake", "community", dt(2026, 12, 5), "x", "")
    source = FakeSource([old, new])
    assert source.fetch(SINCE, plan()) == [new]
    assert source.kind == "fake"
    assert source.story_key_of(new) == "a.test/2"
