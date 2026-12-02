"""Event ingestion: Kafka produce throughput (with PostgreSQL and MongoDB as context for the same events)
and the Kafka produce -> consume latency of one message at a time."""
from __future__ import annotations

import json
import time
import uuid

import psycopg2.extras
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition
from pymongo import MongoClient, WriteConcern

from bench import cleanup, datagen, names, stats
from bench.config import BenchConfig, Endpoints
from bench.workloads.common import make_record, throughput_samples

BATCH = 1000
PRODUCER_CONFIG = {"acks": "all", "linger.ms": 5, "compression.type": "none"}

PG_EVENTS = """
create table eventos (event_id text primary key, ts timestamp not null, session_id text not null,
                      comprador_hash text not null, producto_id int not null, tipo text not null, canal text not null)
"""


def kafka_produce_all(producer: Producer, topic: str, payloads: list[bytes], keys: list[bytes]) -> None:
    errors = []

    def on_delivery(error, _message):
        if error is not None:
            errors.append(error)

    for payload, key in zip(payloads, keys):
        while True:
            try:
                producer.produce(topic, value=payload, key=key, on_delivery=on_delivery)
                break
            except BufferError:  # local queue full: let the client send before queueing more
                producer.poll(0.1)
        producer.poll(0)
    producer.flush(60)
    if errors:
        raise KafkaException(errors[0])


def run(cfg: BenchConfig, endpoints: Endpoints, dataset: datagen.Dataset) -> list[dict]:
    events = datagen.make_events(cfg, cfg.events)
    payloads = [json.dumps(e, separators=(",", ":")).encode() for e in events]
    keys = [e["session_id"].encode() for e in events]
    avg_bytes = round(sum(len(p) for p in payloads) / len(payloads))
    base = {"items": len(events), "message_bytes": avg_bytes}
    records = []

    # Kafka throughput
    cleanup.create_kafka_topic(endpoints, names.KAFKA_TOPIC)
    producer = Producer({"bootstrap.servers": endpoints.kafka_bootstrap, **PRODUCER_CONFIG})
    durations = stats.timed_repetitions(lambda: kafka_produce_all(producer, names.KAFKA_TOPIC, payloads, keys),
                                        cfg.repetitions, cfg.warmup)
    records.append(make_record("event_ingest", "kafka", throughput_samples(durations, len(events)), unit="events/s",
                               better="higher", sample_kind="run", warmup=cfg.warmup,
                               params={**base, **{k.replace(".", "_"): v for k, v in PRODUCER_CONFIG.items()},
                                       "durability": "acks=all, one broker, flush at the end"}))

    # PostgreSQL and MongoDB for the same events
    conn = cleanup.pg_connect(endpoints, names.PG_DATABASE)
    try:
        with conn.cursor() as cur:
            cur.execute(PG_EVENTS)
        conn.commit()
        rows = [(e["event_id"], e["ts"], e["session_id"], e["comprador_hash"], e["producto_id"], e["tipo"], e["canal"])
                for e in events]

        def pg_prepare():
            with conn.cursor() as cur:
                cur.execute("truncate eventos")
            conn.commit()

        def pg_insert():
            with conn.cursor() as cur:
                for start in range(0, len(rows), BATCH):
                    psycopg2.extras.execute_values(cur, "insert into eventos values %s", rows[start:start + BATCH],
                                                   page_size=BATCH)
            conn.commit()

        durations = stats.timed_repetitions(pg_insert, cfg.repetitions, cfg.warmup, prepare=pg_prepare)
        records.append(make_record("event_ingest", "postgresql", throughput_samples(durations, len(events)),
                                   unit="events/s", better="higher", sample_kind="run", warmup=cfg.warmup,
                                   params={**base, "durability": "synchronous_commit on, one transaction, primary key"}))
    finally:
        conn.close()

    mongo = MongoClient(endpoints.mongo_uri, serverSelectionTimeoutMS=10000)
    try:
        db = mongo.get_database(names.MONGO_DATABASE, write_concern=WriteConcern(w=1, j=True))

        def mongo_insert():
            for start in range(0, len(events), BATCH):
                db.eventos.insert_many([{"_id": e["event_id"], **e} for e in events[start:start + BATCH]], ordered=False)

        durations = stats.timed_repetitions(mongo_insert, cfg.repetitions, cfg.warmup, prepare=db.eventos.drop)
        records.append(make_record("event_ingest", "mongodb", throughput_samples(durations, len(events)),
                                   unit="events/s", better="higher", sample_kind="run", warmup=cfg.warmup,
                                   params={**base, "durability": "w=1,j=true, insert_many unordered"}))
    finally:
        mongo.close()

    records.append(_e2e_latency(cfg, endpoints, events))
    return records


def _e2e_latency(cfg: BenchConfig, endpoints: Endpoints, events: list[dict]) -> dict:
    """Produce one message, wait until a consumer receives it, repeat. The sample is the time between
    the `produce` call and the delivery to the consumer (broker append + fetch)."""
    topic = names.KAFKA_TOPIC
    producer = Producer({"bootstrap.servers": endpoints.kafka_bootstrap, "acks": "all", "linger.ms": 0})
    consumer = Consumer({"bootstrap.servers": endpoints.kafka_bootstrap, "group.id": f"bench-{uuid.uuid4().hex[:8]}",
                         "enable.auto.commit": False, "auto.offset.reset": "latest", "fetch.wait.max.ms": 100})
    try:
        partition = TopicPartition(topic, 0)
        _, high = consumer.get_watermark_offsets(partition, timeout=15)
        consumer.assign([TopicPartition(topic, 0, high)])
        samples: list[float] = []

        def round_trip(index: int) -> float:
            marker = f"{uuid.uuid4().hex}-{index}".encode()
            start = time.perf_counter()
            producer.produce(topic, value=marker)
            deadline = start + 15
            while True:
                producer.poll(0)
                message = consumer.poll(0.5)
                if message is not None and not message.error() and message.value() == marker:
                    return (time.perf_counter() - start) * 1000
                if time.perf_counter() > deadline:
                    raise TimeoutError("message was not consumed within 15 s")

        for repetition in range(cfg.warmup + cfg.repetitions):
            batch = [round_trip(i) for i in range(cfg.latency_events)]
            if repetition >= cfg.warmup:
                samples += batch
    finally:
        consumer.close()
        producer.flush(10)
    return make_record("kafka_e2e_latency", "kafka", samples, unit="ms", better="lower", sample_kind="operation",
                       warmup=cfg.warmup, params={"per_repetition": cfg.latency_events, "linger_ms": 0, "acks": "all",
                                                  "consumer": "assigned at the end offset, one partition"})
