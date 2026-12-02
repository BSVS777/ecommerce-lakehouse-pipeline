"""Seeded synthetic data for the benchmark: products with variable attributes, orders with lines and
clickstream-like events. Pure Python, deterministic for a given seed, identical for every engine."""
from __future__ import annotations

import hashlib
import random
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations

from bench.config import BenchConfig

BASE_DATE = datetime(2026, 8, 31)  # the 90 days before the reference date 2026-11-30 of the generators
WINDOW_DAYS = 90

# Attribute names and values differ per category (that is the point of the catalog workload).
CATEGORY_ATTRIBUTES: dict[str, dict[str, list]] = {
    "electronica": {"color": ["negro", "plata", "azul"], "marca": ["Aurora", "Bolt", "Cima", "Delta"],
                    "ram_gb": [4, 8, 16, 32], "almacenamiento_gb": [64, 128, 256, 512]},
    "moda": {"color": ["negro", "blanco", "rojo", "azul"], "talla": ["S", "M", "L", "XL"],
             "material": ["algodon", "lino", "poliester"], "genero": ["mujer", "hombre", "unisex"]},
    "hogar": {"color": ["blanco", "gris", "madera"], "material": ["madera", "metal", "plastico"],
              "ancho_cm": [40, 60, 80, 120]},
    "deportes": {"deporte": ["futbol", "ciclismo", "natacion", "tenis"], "talla": ["S", "M", "L"],
                 "peso_kg": [1, 2, 5, 10]},
    "juguetes": {"edad_min": [3, 6, 9, 12], "bateria": ["si", "no"], "piezas": [10, 50, 100, 500]},
    "libros": {"idioma": ["es", "en", "fr"], "paginas": [100, 250, 400, 800], "tapa": ["blanda", "dura"]},
    "belleza": {"tipo_piel": ["seca", "grasa", "mixta"], "volumen_ml": [30, 50, 100, 250],
                "organico": ["si", "no"]},
    "alimentos": {"origen": ["CR", "CO", "MX", "ES"], "peso_g": [250, 500, 1000], "organico": ["si", "no"],
                  "sin_gluten": ["si", "no"]},
}
CATEGORIES = tuple(CATEGORY_ATTRIBUTES)
STATES = ("pagado", "enviado", "entregado", "cancelado")
EVENT_TYPES = ("view", "add_to_cart", "checkout", "purchase")
EVENT_WEIGHTS = (70, 17, 8, 5)
OPTIONAL_ATTRIBUTE_PROBABILITY = 0.85


@dataclass(frozen=True)
class Dataset:
    products: list
    orders: list


def _rng(cfg: BenchConfig, stream: str) -> random.Random:
    return random.Random(f"{cfg.seed}:bench:{stream}")


def make_products(cfg: BenchConfig) -> list[dict]:
    rng = _rng(cfg, "products")
    products = []
    for product_id in range(1, cfg.products + 1):
        categoria = rng.choice(CATEGORIES)
        spec = CATEGORY_ATTRIBUTES[categoria]
        attrs = {key: rng.choice(values) for key, values in spec.items()
                 if rng.random() < OPTIONAL_ATTRIBUTE_PROBABILITY}
        products.append({"id": product_id, "categoria": categoria, "nombre": f"{categoria}-{product_id:05d}",
                         "precio": round(rng.uniform(2, 900), 2), "attrs": attrs})
    return products


def make_orders(cfg: BenchConfig, products: list[dict]) -> list[dict]:
    rng = _rng(cfg, "orders")
    orders = []
    for order_id in range(1, cfg.orders + 1):
        lines = []
        for _ in range(rng.choices((1, 2, 3), weights=(65, 25, 10))[0]):
            product = rng.choice(products)
            lines.append({"producto_id": product["id"], "categoria": product["categoria"],
                          "cantidad": rng.randint(1, 4), "precio_unitario": product["precio"]})
        fecha = BASE_DATE + timedelta(days=rng.randrange(WINDOW_DAYS), seconds=rng.randrange(86400))
        orders.append({"id": order_id, "comprador_id": rng.randint(1, 2000), "vendedor_id": rng.randint(1, 50),
                       "estado": rng.choice(STATES), "fecha": fecha,
                       "monto": round(sum(l["cantidad"] * l["precio_unitario"] for l in lines), 2),
                       "lines": lines})
    return orders


def make_dataset(cfg: BenchConfig) -> Dataset:
    products = make_products(cfg)
    return Dataset(products=products, orders=make_orders(cfg, products))


def expected_aggregate(dataset: Dataset) -> dict[tuple[str, str], float]:
    """Ground truth of the aggregation workload: amount per (category, 'YYYY-MM')."""
    totals: dict[tuple[str, str], float] = {}
    for order in dataset.orders:
        mes = order["fecha"].strftime("%Y-%m")
        for line in order["lines"]:
            key = (line["categoria"], mes)
            totals[key] = totals.get(key, 0.0) + line["cantidad"] * line["precio_unitario"]
    return totals


def pick_catalog_query(dataset: Dataset) -> tuple[str, dict]:
    """A category and two attribute equalities that match as many products as any other pair."""
    counts: Counter = Counter()
    for product in dataset.products:
        items = sorted(product["attrs"].items())
        for first, second in combinations(items, 2):
            counts[(product["categoria"], first, second)] += 1
    if not counts:
        raise ValueError("the dataset has no product with two attributes")
    best = max(counts.items(), key=lambda kv: (kv[1], repr(kv[0])))[0]
    categoria, first, second = best
    return categoria, {first[0]: first[1], second[0]: second[1]}


def expected_catalog_matches(dataset: Dataset, categoria: str, filters: dict) -> int:
    return sum(1 for p in dataset.products
               if p["categoria"] == categoria and all(p["attrs"].get(k) == v for k, v in filters.items()))


def make_events(cfg: BenchConfig, n: int) -> list[dict]:
    """Clickstream-like events (about 250 bytes of JSON each)."""
    rng = _rng(cfg, "events")
    events = []
    for i in range(n):
        buyer = rng.randint(1, 2000)
        events.append({
            "event_id": f"{cfg.seed:x}-{i:08d}",
            "ts": (BASE_DATE + timedelta(seconds=i)).isoformat(timespec="seconds"),
            "session_id": f"s{rng.randint(1, max(n // 5, 1)):07d}",
            "comprador_hash": hashlib.sha256(f"{cfg.seed}:{buyer}".encode()).hexdigest(),
            "producto_id": rng.randint(1, cfg.products),
            "tipo": rng.choices(EVENT_TYPES, weights=EVENT_WEIGHTS)[0],
            "canal": rng.choice(("web", "app")),
        })
    return events
