"""Pure clickstream generator: sessions walk the view -> cart -> checkout -> purchase funnel.

Funnel probabilities come from the same per-product latent parameters that
weight the OLTP orders (`_popularidad`, `_p_cart`, `_p_checkout`, `_p_purchase`),
so product views and sales stay coherent across sources.
"""
from __future__ import annotations

import random
import uuid
from datetime import date, datetime, timedelta, timezone
from itertools import accumulate
from typing import Callable, Iterator

from config import Config, rng_for
from dirty import duplicate_events
from relational import CANALES, HOUR_WEIGHTS

FUNNEL_STAGES = ["view", "add_to_cart", "checkout", "purchase"]


class _Context:
    def __init__(self, productos: list[dict]):
        self.productos = productos
        self.cum_weights = list(accumulate(p["_popularidad"] for p in productos))


def _fmt(moment: datetime) -> str:
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _pick_products(rng: random.Random, ctx: _Context) -> list[dict]:
    wanted = 1 + (rng.random() < 0.35) + (rng.random() < 0.15)
    picked: dict[int, dict] = {}
    for _ in range(wanted):
        producto = rng.choices(ctx.productos, cum_weights=ctx.cum_weights)[0]
        picked.setdefault(producto["id"], producto)  # one funnel per product per session
    return list(picked.values())


def _make_session(cfg: Config, ctx: _Context, rng: random.Random, start: datetime) -> list[dict]:
    session_id = _uuid(rng)
    canal = rng.choices(CANALES, weights=[55, 45])[0]

    plan = []
    for producto in _pick_products(rng, ctx):
        depth = 1
        if rng.random() < producto["_p_cart"]:
            depth = 2
            if rng.random() < producto["_p_checkout"]:
                depth = 3
                if rng.random() < producto["_p_purchase"]:
                    depth = 4
        plan.append((producto, depth))

    # Browsing-only sessions may be anonymous; checking out requires a logged-in buyer.
    deepest = max(depth for _, depth in plan)
    anonymous = deepest <= 2 and rng.random() < 0.35
    comprador_id = None if anonymous else rng.randint(1, cfg.n_compradores)

    events, moment = [], start
    for producto, depth in plan:
        for stage in FUNNEL_STAGES[:depth]:
            moment += timedelta(seconds=rng.randint(3, 90))
            events.append(
                {
                    "event_id": _uuid(rng),
                    "session_id": session_id,
                    "comprador_id": comprador_id,
                    "producto_id": producto["id"],
                    "canal": canal,
                    "tipo": stage,
                    "ts": _fmt(moment),
                }
            )
    return events


def _generate_day(cfg: Config, ctx: _Context, day: date) -> list[dict]:
    rng = rng_for(cfg, f"clickstream:{day.isoformat()}")
    midnight = datetime(day.year, day.month, day.day)
    events = []
    for _ in range(round(cfg.sessions_per_day * rng.uniform(0.8, 1.2))):
        hour = rng.choices(range(24), weights=HOUR_WEIGHTS)[0]
        start = midnight + timedelta(seconds=hour * 3600 + rng.randrange(3600))
        events.extend(_make_session(cfg, ctx, rng, start))
    return events


def generate_backfill(cfg: Config, productos: list[dict], days: int) -> list[dict]:
    """Historical events for the `days` days before the reference date, in time order.

    Includes the configured number of exact duplicate events (producer retries).
    """
    if days <= 0:
        return []
    ctx = _Context(productos)
    events: list[dict] = []
    for offset in range(days, 0, -1):
        events.extend(_generate_day(cfg, ctx, cfg.reference_date - timedelta(days=offset)))
    events.sort(key=lambda e: e["ts"])  # stable: keeps in-session order for equal timestamps
    return duplicate_events(events, rng_for(cfg, "dirty:eventos_duplicados"), cfg.dirty_eventos_duplicados)


def live_events(
    cfg: Config, productos: list[dict], rng: random.Random, clock: Callable[[], datetime]
) -> Iterator[dict]:
    """Endless stream; each event is stamped with `clock()` at the moment it is emitted."""
    ctx = _Context(productos)
    while True:
        for event in _make_session(cfg, ctx, rng, datetime(2000, 1, 1)):
            yield {**event, "ts": _fmt(clock())}
