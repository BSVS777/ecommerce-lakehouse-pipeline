"""Controlled dirty-data injection.

Every function mutates the rows in place, touches exactly `count` rows (or
fewer when the table is smaller) and is driven by a caller-supplied RNG, so the
result is reproducible. The quality stage later detects and rejects these.
"""
from __future__ import annotations

import random
from datetime import timedelta

CANAL_VARIANTS = {
    "web": ["WEB ", " web", "Web"],
    "app": [" APP", "App", "app "],
}


def pick_indices(rng: random.Random, size: int, count: int) -> list[int]:
    return rng.sample(range(size), min(count, size))


def corrupt_monto(pedidos: list[dict], rng: random.Random, count: int) -> list[dict]:
    """Orders whose amount is zero or negative."""
    for i in pick_indices(rng, len(pedidos), count):
        original = pedidos[i]["monto"]
        pedidos[i]["monto"] = rng.choice([0.0, -abs(original), -1.0])
    return pedidos


def corrupt_correo(compradores: list[dict], rng: random.Random, count: int) -> list[dict]:
    """Malformed email addresses (no @, double @, no domain dot)."""
    for i in pick_indices(rng, len(compradores), count):
        user, _, domain = compradores[i]["correo"].partition("@")
        compradores[i]["correo"] = rng.choice(
            [f"{user}.{domain}", f"{user}@@{domain}", f"{user}@{domain.split('.')[0]}"]
        )
    return compradores


def corrupt_canal(pedidos: list[dict], rng: random.Random, count: int) -> list[dict]:
    """Channel with inconsistent casing or stray spaces (e.g. 'WEB ')."""
    for i in pick_indices(rng, len(pedidos), count):
        pedidos[i]["canal"] = rng.choice(CANAL_VARIANTS[pedidos[i]["canal"]])
    return pedidos


def corrupt_puntaje(resenas: list[dict], rng: random.Random, count: int) -> list[dict]:
    """Review scores outside the valid 1-5 range (0 or 6)."""
    for i in pick_indices(rng, len(resenas), count):
        resenas[i]["puntaje"] = rng.choice([0, 6])
    return resenas


def orphan_producto(resenas: list[dict], rng: random.Random, count: int, max_producto_id: int) -> list[dict]:
    """Reviews pointing to a product that does not exist in the OLTP catalog."""
    for offset, i in enumerate(pick_indices(rng, len(resenas), count), start=1):
        resenas[i]["producto_id"] = max_producto_id + 1000 + offset
    return resenas


def invert_entrega(envios: list[dict], rng: random.Random, count: int) -> list[dict]:
    """Shipments delivered before they were dispatched."""
    delivered = [i for i, e in enumerate(envios) if e["fecha_entrega"] is not None]
    for i in rng.sample(delivered, min(count, len(delivered))):
        envios[i]["fecha_entrega"] = envios[i]["fecha_despacho"] - timedelta(hours=rng.uniform(1, 72))
    return envios


def duplicate_events(events: list[dict], rng: random.Random, count: int) -> list[dict]:
    """Re-delivered clickstream events: exact copies placed right after the original."""
    for i in sorted(pick_indices(rng, len(events), count), reverse=True):
        events.insert(i + 1, dict(events[i]))
    return events
