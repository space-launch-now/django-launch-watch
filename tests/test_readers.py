import json
from types import SimpleNamespace

import pytest

from launch_watch import AnthropicReader, Hit, Reading, RecordedReader
from launch_watch.readers.recorded import NONE_READING
from tests.factories import dt, launch

HIT = Hit(
    "https://a.test/1",
    "snapi",
    "community",
    dt(2026, 12, 8),
    "Zephyr 7 now targets March 5 at 14:10 UTC.",
    "a",
)

GOOD = {
    "launch_key": "L1",
    "found_net": "2027-03-05T14:10:00",
    "precision": "minute",
    "zone": "UTC",
    "quote": "March 5 at 14:10 UTC",
    "is_new_launch": False,
    "window": False,
    "confidence": 0.9,
}


class FakeClient:
    def __init__(self, text, tokens_in=100, tokens_out=20):
        self.text = text
        self.calls = []
        self.messages = self
        self.usage = SimpleNamespace(input_tokens=tokens_in, output_tokens=tokens_out)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(text=self.text)], usage=self.usage)


def reader_for(text, **kw):
    client = FakeClient(text, **kw)
    return AnthropicReader(client, "model-x"), client


def test_good_json():
    reader, client = reader_for(json.dumps(GOOD))
    reading = reader.read(HIT, [launch()])
    assert reading.launch_key == "L1"
    assert reading.found_net.isoformat() == "2027-03-05T14:10:00"
    assert (reading.precision, reading.zone, reading.confidence) == ("minute", "UTC", 0.9)
    assert reading.quote == "March 5 at 14:10 UTC"
    assert not reading.is_new_launch and not reading.is_window
    call = client.calls[0]
    assert call["model"] == "model-x"
    assert "L1" in call["system"] and "Zephyr 7" in call["system"]
    assert "Orion Relay A" in call["system"] and "never decide" in call["system"]
    assert HIT.text in call["messages"][0]["content"]


def test_usage_adds_up():
    reader, _ = reader_for(json.dumps(GOOD), tokens_in=100, tokens_out=20)
    reader.read(HIT, [launch()])
    reader.read(HIT, [launch()])
    assert (reader.usage_in, reader.usage_out) == (200, 40)


def test_code_fenced_json():
    reader, _ = reader_for("Here you go:\n```json\n" + json.dumps(GOOD) + "\n```")
    assert reader.read(HIT, [launch()]).launch_key == "L1"


def test_bad_json_is_a_none_reading():
    reader, _ = reader_for("I think it is March.")
    reading = reader.read(HIT, [launch()])
    assert reading.launch_key is None and reading.found_net is None
    assert reading.confidence == 0.0 and not reading.is_new_launch


def test_unknown_candidate_key_is_dropped_and_bad_precision_is_none():
    reader, _ = reader_for(json.dumps(GOOD | {"launch_key": "ZZ"}))
    assert reader.read(HIT, [launch()]).launch_key is None
    reader, _ = reader_for(json.dumps(GOOD | {"precision": "fortnight"}))
    assert reader.read(HIT, [launch()]).found_net is None


def test_window_new_launch_and_clamped_confidence():
    reader, _ = reader_for(
        json.dumps(GOOD | {"window": True, "is_new_launch": True, "confidence": 4, "zone": None})
    )
    reading = reader.read(HIT, [launch()])
    assert reading.is_window and reading.is_new_launch
    assert reading.confidence == 1.0 and reading.zone is None


def test_confidence_too_large_for_a_float_is_a_none_reading():
    reader, _ = reader_for(json.dumps(GOOD | {"confidence": 10**400}))
    assert reader.read(HIT, [launch()]) == NONE_READING


# Deeper than any JSON decoder stack on the supported Pythons.
DEPTH = 500_000
DEEP_OBJECT = '{"a":' * DEPTH + "1" + "}" * DEPTH


@pytest.mark.parametrize(
    "reply",
    ["[" * DEPTH + "]" * DEPTH, DEEP_OBJECT, f"Here it is: {DEEP_OBJECT} Done."],
    ids=["array", "object", "object-in-prose"],
)
def test_very_deep_json_is_a_none_reading(reply):
    reader, _ = reader_for(reply)
    assert reader.read(HIT, [launch()]) == NONE_READING


class TooDeepToPrint:
    def __str__(self):
        raise RecursionError


def test_a_value_that_str_cannot_render_is_a_none_reading(monkeypatch):
    # Some builds (Linux, Python 3.14) parse a depth that str() cannot render. The limit
    # differs by build, so stub the parsed value.
    monkeypatch.setattr(json, "loads", lambda _: {"precision": TooDeepToPrint()})
    reader, _ = reader_for("{}")
    assert reader.read(HIT, [launch()]) == NONE_READING


def test_recorded_reader_returns_reply_or_none_and_records():
    canned = Reading("L1", dt(2027, 3, 5), "day", None, "q", False, 0.8)
    reader = RecordedReader({HIT.url: canned})
    assert reader.read(HIT, [launch()]) is canned
    other = Hit("https://b.test/", "snapi", "community", dt(2026, 12, 8), "t", "")
    assert reader.read(other, []).launch_key is None
    assert [h.url for h, _ in reader.calls] == [HIT.url, "https://b.test/"]
