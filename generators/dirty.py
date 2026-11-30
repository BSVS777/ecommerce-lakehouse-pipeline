"""Controlled dirty-data injection.

Every function mutates the rows in place, touches exactly `count` rows (or
fewer when the table is smaller) and is driven by a caller-supplied RNG, so the
result is reproducible. The quality stage later detects and rejects these.
"""
from __future__ import annotations

import random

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
