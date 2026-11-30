"""Kafka clickstream producer: historical backfill first, then live events.

Backfill is skipped when disabled (BACKFILL_DAYS=0) or when the topic already
holds messages, so restarting the container never re-sends the history.
"""
from __future__ import annotations

import json
import os
import signal
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import islice
from typing import Callable, Mapping

from clickstream import generate_backfill, live_events
from config import Config, rng_for


@dataclass(frozen=True)
class ProducerSettings:
    bootstrap: str = "kafka:9092"
    topic: str = "clickstream"
    backfill_days: int = 90
    live_events_per_sec: float = 2.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ProducerSettings":
        env = os.environ if env is None else env
        return cls(
            bootstrap=env.get("KAFKA_BOOTSTRAP") or cls.bootstrap,
            topic=env.get("CLICKSTREAM_TOPIC") or cls.topic,
            backfill_days=int(env.get("BACKFILL_DAYS") or cls.backfill_days),
            live_events_per_sec=float(env.get("LIVE_EVENTS_PER_SEC") or cls.live_events_per_sec),
        )


delivery_errors: list[str] = []


def _on_delivery(error, _message) -> None:
    if error is not None:
        delivery_errors.append(str(error))


def _produce(producer, topic: str, event: dict) -> None:
    payload = json.dumps(event, separators=(",", ":"))
    while True:
        try:
            producer.produce(topic, value=payload, key=event["session_id"], on_delivery=_on_delivery)
            return
        except BufferError:  # local queue full: serve delivery callbacks, then retry
            producer.poll(0.5)


def publish_events(producer, topic: str, events: list[dict]) -> int:
    for count, event in enumerate(events, start=1):
        _produce(producer, topic, event)
        if count % 1000 == 0:
            producer.poll(0)
    producer.flush()
    return len(events)


def run_backfill(
    cfg: Config, productos: list[dict], producer, topic: str, days: int, topic_has_messages: bool
) -> int:
    if days <= 0 or topic_has_messages:
        return 0
    return publish_events(producer, topic, generate_backfill(cfg, productos, days))


def run_live(
    cfg: Config,
    productos: list[dict],
    producer,
    topic: str,
    events_per_sec: float,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    sleep: Callable[[float], None] = time.sleep,
    max_events: int | None = None,
) -> int:
    if events_per_sec <= 0:
        return 0
    sent = 0
    try:
        for event in islice(live_events(cfg, productos, rng_for(cfg, "live"), clock), max_events):
            _produce(producer, topic, event)
            producer.poll(0)
            sent += 1
            sleep(1.0 / events_per_sec)
    finally:
        producer.flush()
    return sent


# ----------------------------------------------------------- Kafka plumbing


def ensure_topic(bootstrap: str, topic: str) -> None:
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": bootstrap})
    admin.list_topics(timeout=15)  # raises if the broker is not reachable yet
    for future in admin.create_topics([NewTopic(topic, num_partitions=1, replication_factor=1)]).values():
        try:
            future.result()
        except Exception as exc:  # noqa: BLE001 - "already exists" is expected on restarts
            if "TOPIC_ALREADY_EXISTS" not in str(exc):
                raise


def topic_has_messages(bootstrap: str, topic: str) -> bool:
    from confluent_kafka import Consumer, TopicPartition

    consumer = Consumer({"bootstrap.servers": bootstrap, "group.id": "producer-probe", "enable.auto.commit": False})
    try:
        low, high = consumer.get_watermark_offsets(TopicPartition(topic, 0), timeout=15, cached=False)
        return high > low
    finally:
        consumer.close()


def _retry(action, attempts: int = 20, delay: float = 3.0):
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except Exception as exc:  # noqa: BLE001
            if attempt == attempts:
                raise
            print(f"  waiting for Kafka ({exc.__class__.__name__}), retry {attempt}/{attempts}", flush=True)
            time.sleep(delay)


def _exit_on_sigterm(_signum, _frame) -> None:
    raise SystemExit(0)


def main() -> None:
    from confluent_kafka import Producer

    from relational import generate_categorias, generate_productos, generate_vendedores

    settings, cfg = ProducerSettings.from_env(), Config.from_env()
    categorias = generate_categorias(cfg)
    productos = generate_productos(cfg, categorias, generate_vendedores(cfg))

    _retry(lambda: ensure_topic(settings.bootstrap, settings.topic))
    producer = Producer({"bootstrap.servers": settings.bootstrap, "linger.ms": 20})

    signal.signal(signal.SIGTERM, _exit_on_sigterm)  # lets run_live flush in its finally block

    has_messages = _retry(lambda: topic_has_messages(settings.bootstrap, settings.topic))
    sent = run_backfill(cfg, productos, producer, settings.topic, settings.backfill_days, has_messages)
    print(f"Backfill: {sent} events sent ({'skipped, topic not empty' if has_messages else 'done'}).", flush=True)
    if delivery_errors:
        print(f"WARNING: {len(delivery_errors)} delivery errors, first: {delivery_errors[0]}", flush=True)

    print(f"Live mode: {settings.live_events_per_sec} events/sec", flush=True)
    run_live(cfg, productos, producer, settings.topic, settings.live_events_per_sec)


if __name__ == "__main__":
    main()
