import re
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from statistics import mean, median

import pytest

from clickstream import generate_backfill, live_events
from config import rng_for
from relational import generate_relational

FUNNEL = ["view", "add_to_cart", "checkout", "purchase"]
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@pytest.fixture(scope="module")
def rel(small_config):
    return generate_relational(small_config)


@pytest.fixture(scope="module")
def events(small_config, rel):
    return generate_backfill(small_config, rel["productos"], days=small_config.window_days)


def test_event_schema(events):
    sample = events[0]
    assert set(sample) == {"event_id", "session_id", "comprador_id", "producto_id", "canal", "tipo", "ts"}
    assert all(e["tipo"] in FUNNEL for e in events)
    assert all(e["canal"] in ("web", "app") for e in events)
    assert all(ISO_UTC.match(e["ts"]) for e in events)
    assert any(e["comprador_id"] is None for e in events)  # anonymous traffic exists


def test_events_reference_known_products_and_buyers(small_config, rel, events):
    products = {p["id"] for p in rel["productos"]}
    assert all(e["producto_id"] in products for e in events)
    assert all(e["comprador_id"] is None or 1 <= e["comprador_id"] <= small_config.n_compradores for e in events)


def test_events_are_chronological_and_inside_the_backfill_window(small_config, events):
    stamps = [datetime.fromisoformat(e["ts"]) for e in events]
    assert stamps == sorted(stamps)
    end = datetime.combine(small_config.reference_date, datetime.min.time(), tzinfo=timezone.utc)
    assert min(stamps) >= end - timedelta(days=small_config.window_days)
    assert max(stamps) < end + timedelta(days=1)  # a session may run past midnight


def test_duplicate_event_ids_match_configuration(small_config, events):
    ids = Counter(e["event_id"] for e in events)
    assert sum(count - 1 for count in ids.values()) == small_config.dirty_eventos_duplicados
    assert max(ids.values()) == 2


def test_backfill_is_deterministic_and_seed_dependent(small_config, rel, events):
    assert generate_backfill(small_config, rel["productos"], days=small_config.window_days) == events
    other_cfg = replace(small_config, seed=small_config.seed + 1)
    other = generate_backfill(other_cfg, generate_relational(other_cfg)["productos"], days=small_config.window_days)
    assert other != events


def test_zero_backfill_days_disables_backfill(small_config, rel):
    assert generate_backfill(small_config, rel["productos"], days=0) == []


def test_session_ids_are_stable_and_funnel_is_ordered_within_a_session(events):
    by_session = {}
    for e in events:
        by_session.setdefault((e["session_id"], e["producto_id"]), []).append(e)
    for steps in by_session.values():
        distinct = {e["event_id"]: e for e in steps}.values()
        order = [FUNNEL.index(e["tipo"]) for e in sorted(distinct, key=lambda e: e["ts"])]
        assert order == sorted(order)


def test_per_product_funnel_is_monotonic_excluding_duplicates(small_config, rel, events):
    unique = {e["event_id"]: e for e in events}.values()
    counts = {p["id"]: Counter() for p in rel["productos"]}
    for e in unique:
        counts[e["producto_id"]][e["tipo"]] += 1
    for per_type in counts.values():
        series = [per_type[t] for t in FUNNEL]
        assert series == sorted(series, reverse=True), per_type


def test_high_views_low_sales_products_show_in_the_clickstream(small_config, rel):
    cfg = replace(small_config, sessions_per_day=300)
    events = generate_backfill(cfg, rel["productos"], days=cfg.window_days)
    views, purchases = Counter(), Counter()
    for e in events:
        if e["tipo"] == "view":
            views[e["producto_id"]] += 1
        elif e["tipo"] == "purchase":
            purchases[e["producto_id"]] += 1
    flagged = [p["id"] for p in rel["productos"] if p["_baja_conversion"]]
    others = [p["id"] for p in rel["productos"] if not p["_baja_conversion"]]
    assert mean(views[i] for i in flagged) > 2 * median(views[i] for i in others)
    assert mean(purchases[i] for i in flagged) < median(purchases[i] for i in others)


def test_clickstream_purchases_correlate_with_order_lines(small_config, rel):
    cfg = replace(small_config, sessions_per_day=300)
    events = generate_backfill(cfg, rel["productos"], days=cfg.window_days)
    purchases = Counter(e["producto_id"] for e in events if e["tipo"] == "purchase")
    sold = Counter(d["producto_id"] for d in rel["detalle_pedido"])
    ids = [p["id"] for p in rel["productos"]]
    xs, ys = [purchases[i] for i in ids], [sold[i] for i in ids]
    mx, my = mean(xs), mean(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    corr = cov / (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5
    assert corr > 0.5


def test_live_events_use_the_clock_and_are_reproducible_apart_from_time(small_config, rel):
    def run(start):
        ticks = iter(start + timedelta(seconds=n) for n in range(10_000))
        stream = live_events(small_config, rel["productos"], rng_for(small_config, "live"), lambda: next(ticks))
        return [next(stream) for _ in range(40)]

    first = run(datetime(2027, 1, 1, tzinfo=timezone.utc))
    second = run(datetime(2027, 6, 1, tzinfo=timezone.utc))
    strip = lambda evs: [{k: v for k, v in e.items() if k != "ts"} for e in evs]  # noqa: E731
    assert strip(first) == strip(second)
    assert [e["ts"] for e in first] != [e["ts"] for e in second]
    assert first[0]["ts"].startswith("2027-01-01T00:00:")
    assert all(ISO_UTC.match(e["ts"]) for e in first)
