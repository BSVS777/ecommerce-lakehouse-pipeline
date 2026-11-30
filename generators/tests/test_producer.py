import json
from datetime import datetime, timezone

import pytest

from producer import ProducerSettings, publish_events, run_backfill, run_live
from relational import generate_relational


class FakeProducer:
    def __init__(self, buffer_errors: int = 0):
        self.messages = []
        self.flushed = 0
        self._buffer_errors = buffer_errors

    def produce(self, topic, value=None, key=None, on_delivery=None):
        if self._buffer_errors:
            self._buffer_errors -= 1
            raise BufferError("queue full")
        self.messages.append((topic, key, value))

    def poll(self, timeout=0):
        return 0

    def flush(self, timeout=None):
        self.flushed += 1
        return 0


@pytest.fixture(scope="module")
def productos(small_config):
    return generate_relational(small_config)["productos"]


def test_settings_defaults_and_overrides():
    defaults = ProducerSettings.from_env({})
    assert defaults.bootstrap == "kafka:9092"
    assert defaults.topic == "clickstream"
    assert defaults.backfill_days == 90
    assert defaults.live_events_per_sec > 0
    custom = ProducerSettings.from_env(
        {"KAFKA_BOOTSTRAP": "localhost:9094", "BACKFILL_DAYS": "0", "LIVE_EVENTS_PER_SEC": "5"}
    )
    assert (custom.bootstrap, custom.backfill_days, custom.live_events_per_sec) == ("localhost:9094", 0, 5.0)


def test_publish_sends_json_keyed_by_session_and_flushes():
    producer = FakeProducer()
    events = [{"event_id": "a", "session_id": "s1", "tipo": "view"}, {"event_id": "b", "session_id": "s2", "tipo": "view"}]
    assert publish_events(producer, "clickstream", events) == 2
    topic, key, value = producer.messages[0]
    assert (topic, key) == ("clickstream", "s1")
    assert json.loads(value) == events[0]
    assert producer.flushed == 1


def test_publish_retries_when_the_local_queue_is_full():
    producer = FakeProducer(buffer_errors=3)
    assert publish_events(producer, "clickstream", [{"event_id": "a", "session_id": "s"}]) == 1
    assert len(producer.messages) == 1


def test_backfill_publishes_all_events_once(small_config, productos):
    producer = FakeProducer()
    sent = run_backfill(small_config, productos, producer, "clickstream", days=5, topic_has_messages=False)
    assert sent == len(producer.messages) > 0
    ids = [json.loads(m[2])["event_id"] for m in producer.messages]
    assert len(ids) - len(set(ids)) <= small_config.dirty_eventos_duplicados


def test_backfill_is_skipped_when_disabled_or_topic_already_has_data(small_config, productos):
    producer = FakeProducer()
    assert run_backfill(small_config, productos, producer, "clickstream", days=0, topic_has_messages=False) == 0
    assert run_backfill(small_config, productos, producer, "clickstream", days=5, topic_has_messages=True) == 0
    assert producer.messages == []


def test_live_mode_emits_at_the_configured_rate(small_config, productos):
    producer, sleeps = FakeProducer(), []
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    sent = run_live(
        small_config, productos, producer, "clickstream", events_per_sec=4.0,
        clock=lambda: now, sleep=sleeps.append, max_events=25,
    )
    assert sent == len(producer.messages) == 25
    assert sleeps == [0.25] * 25
    assert json.loads(producer.messages[0][2])["ts"] == "2027-01-01T00:00:00Z"


def test_live_mode_is_off_when_rate_is_zero(small_config, productos):
    producer = FakeProducer()
    assert run_live(small_config, productos, producer, "clickstream", events_per_sec=0, max_events=5) == 0
