"""Pure generators for the OLTP (PostgreSQL) side of the marketplace.

Every function returns plain lists of dicts and depends only on `Config`, so
the same seed always yields the same data. Keys starting with `_` are latent
generator state (seller speed, product popularity, shipment plan): other
generators read them, loaders never persist them.
"""
from __future__ import annotations

import hashlib
import random
import re
import unicodedata
from datetime import datetime, time, timedelta

from faker import Faker

from catalog_data import ADJETIVOS, CATEGORIAS, MARCAS, PROVINCIAS
from config import Config, rng_for
from dirty import corrupt_canal, corrupt_correo, corrupt_monto

CANALES = ["web", "app"]
METODOS_PAGO = ["tarjeta", "sinpe", "transferencia"]

# Couriers; `horas_transito` is the (min, max) transit time after dispatch.
MENSAJERIAS = [
    {"id": 1, "nombre": "Correos Rapidos CR", "cobertura": "nacional", "horas_transito": (48, 96)},
    {"id": 2, "nombre": "TicoEnvios", "cobertura": "nacional", "horas_transito": (36, 72)},
    {"id": 3, "nombre": "Express GAM", "cobertura": "gam", "horas_transito": (12, 36)},
    {"id": 4, "nombre": "Motoenvios Urbanos", "cobertura": "gam", "horas_transito": (6, 24)},
]

# Relative traffic by hour of day (evening peak).
HOUR_WEIGHTS = [1, 1, 1, 1, 1, 2, 3, 4, 5, 6, 6, 6, 7, 6, 6, 6, 6, 7, 8, 9, 9, 7, 4, 2]


def _faker(cfg: Config, stream: str) -> Faker:
    fake = Faker("es_MX")
    digest = hashlib.sha256(f"{cfg.seed}:{stream}".encode()).digest()
    fake.seed_instance(int.from_bytes(digest[:8], "big"))
    return fake


def _slug(text: str, limit: int = 24) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", ascii_text.lower())[:limit] or "x"


def window_bounds(cfg: Config) -> tuple[datetime, datetime]:
    """[start, end) of the activity window; `end` is the reference date at 00:00 UTC."""
    end = datetime.combine(cfg.reference_date, time.min)
    return end - timedelta(days=cfg.window_days), end


def _before(rng: random.Random, anchor: datetime, min_days: float, max_days: float) -> datetime:
    return (anchor - timedelta(days=rng.uniform(min_days, max_days))).replace(microsecond=0)


def generate_categorias(cfg: Config) -> list[dict]:
    assert cfg.n_categorias <= len(CATEGORIAS), "n_categorias exceeds the built-in category list"
    start, _ = window_bounds(cfg)
    created = start - timedelta(days=700)
    return [
        {"id": i, "nombre": spec["nombre"], "created_at": created, "updated_at": created}
        for i, spec in enumerate(CATEGORIAS[: cfg.n_categorias], start=1)
    ]


def generate_vendedores(cfg: Config) -> list[dict]:
    rng, fake = rng_for(cfg, "vendedores"), _faker(cfg, "vendedores")
    start, _ = window_bounds(cfg)
    slow = set(rng.sample(range(1, cfg.n_vendedores + 1), cfg.n_vendedores_lentos))
    rows = []
    for i in range(1, cfg.n_vendedores + 1):
        nombre = fake.company()
        created = _before(rng, start, 30, 600)
        lento = i in slow
        rows.append(
            {
                "id": i,
                "nombre": nombre,
                "correo": f"ventas{i}@{_slug(nombre)}.example.com",
                "provincia": rng.choice(PROVINCIAS),
                "created_at": created,
                "updated_at": created,
                "_lento": lento,
                # Mean hours between order and dispatch: the latent seller speed.
                "_horas_despacho": round(rng.uniform(72, 120) if lento else rng.uniform(10, 36), 1),
            }
        )
    return rows


def generate_compradores(cfg: Config) -> list[dict]:
    rng, fake = rng_for(cfg, "compradores"), _faker(cfg, "compradores")
    start, _ = window_bounds(cfg)
    rows = []
    for i in range(1, cfg.n_compradores + 1):
        nombre = fake.name()
        provincia = rng.choice(PROVINCIAS)
        created = _before(rng, start, 1, 700)
        rows.append(
            {
                "id": i,
                "nombre": nombre,
                "correo": f"{_slug(nombre)}{i}@example.com",
                "direccion": f"{fake.street_address()}, {provincia}".replace("\n", ", "),
                "provincia": provincia,
                "created_at": created,
                "updated_at": created,
            }
        )
    return rows


def _funnel_probabilities(conversion: float) -> tuple[float, float, float]:
    """Per-product funnel: view -> cart -> checkout -> purchase, driven by `conversion`."""
    p_cart = min(0.5, 0.12 + 3 * conversion)
    p_checkout = 0.55
    p_purchase = min(0.95, conversion / (p_cart * p_checkout))
    return p_cart, p_checkout, p_purchase


def generate_productos(cfg: Config, categorias: list[dict], vendedores: list[dict]) -> list[dict]:
    rng = rng_for(cfg, "productos")
    start, _ = window_bounds(cfg)
    owners = [vendedores[i % len(vendedores)]["id"] for i in range(cfg.n_productos)]
    rng.shuffle(owners)
    low_conversion = set(rng.sample(range(1, cfg.n_productos + 1), cfg.n_productos_baja_conversion))
    rows = []
    for i in range(1, cfg.n_productos + 1):
        categoria = rng.choice(categorias)
        spec = CATEGORIAS[categoria["id"] - 1]
        created = _before(rng, start, 10, 500)
        updated = created
        if rng.random() < 0.15:  # price/stock edits during the window feed incremental loads
            updated = created + (start - created) + timedelta(days=rng.uniform(0, cfg.window_days))
        baja = i in low_conversion
        popularidad = rng.uniform(8, 12) if baja else rng.lognormvariate(0, 0.9)
        conversion = rng.uniform(0.0003, 0.001) if baja else rng.uniform(0.01, 0.08)
        p_cart, p_checkout, p_purchase = _funnel_probabilities(conversion)
        rows.append(
            {
                "id": i,
                "vendedor_id": owners[i - 1],
                "categoria_id": categoria["id"],
                "nombre": f"{rng.choice(spec['sustantivos'])} {rng.choice(ADJETIVOS)} {rng.choice(MARCAS)}",
                "precio": round(rng.uniform(*spec["precio"]), -2),
                "activo": rng.random() > 0.04,
                "created_at": created,
                "updated_at": updated.replace(microsecond=0),
                "_popularidad": popularidad,
                "_conversion": conversion,
                "_p_cart": p_cart,
                "_p_checkout": p_checkout,
                "_p_purchase": p_purchase,
                "_baja_conversion": baja,
            }
        )
    return rows


def plan_envio(rng: random.Random, created: datetime, vendedor: dict) -> dict:
    """Shipment timeline for one order: dispatch delay follows the seller's latent speed."""
    mensajeria = rng.choice(MENSAJERIAS)
    delay = vendedor["_horas_despacho"] * rng.uniform(0.5, 1.5)
    despacho = created + timedelta(hours=delay)
    low, high = mensajeria["horas_transito"]
    entrega = despacho + timedelta(hours=rng.uniform(low, high))
    return {
        "_mensajeria_id": mensajeria["id"],
        "_despacho": despacho.replace(microsecond=0),
        "_entrega": entrega.replace(microsecond=0),
    }


def _order_datetimes(cfg: Config, rng: random.Random) -> list[datetime]:
    start, _ = window_bounds(cfg)
    hours = list(range(24))
    stamps = []
    for _ in range(cfg.n_pedidos):
        day = rng.randrange(cfg.window_days)
        hour = rng.choices(hours, weights=HOUR_WEIGHTS)[0]
        stamps.append(start + timedelta(days=day, hours=hour, seconds=rng.randrange(3600)))
    return sorted(stamps)


def generate_ventas(
    cfg: Config, compradores: list[dict], productos: list[dict], vendedores: list[dict]
) -> tuple[list[dict], list[dict], list[dict]]:
    """Orders, order lines and payments. Each order belongs to exactly one seller."""
    rng = rng_for(cfg, "pedidos")
    _, end = window_bounds(cfg)
    vendedor_by_id = {v["id"]: v for v in vendedores}
    weight = {p["id"]: p["_popularidad"] * p["_conversion"] for p in productos}
    by_vendedor: dict[int, list[dict]] = {}
    for p in productos:
        by_vendedor.setdefault(p["vendedor_id"], []).append(p)
    all_weights = [weight[p["id"]] for p in productos]

    pedidos, detalles, pagos = [], [], []
    detalle_id = 0
    for pedido_id, created in enumerate(_order_datetimes(cfg, rng), start=1):
        first = rng.choices(productos, weights=all_weights)[0]
        vendedor = vendedor_by_id[first["vendedor_id"]]
        candidates = [p for p in by_vendedor[vendedor["id"]] if p["id"] != first["id"]]
        extra = min(len(candidates), rng.choices([0, 1, 2], weights=[70, 22, 8])[0])
        lines = [first]
        for _ in range(extra):
            pick = rng.choices(candidates, weights=[weight[p["id"]] for p in candidates])[0]
            candidates.remove(pick)
            lines.append(pick)

        monto = 0.0
        for producto in lines:
            detalle_id += 1
            cantidad = rng.choices([1, 2, 3], weights=[70, 20, 10])[0]
            subtotal = round(producto["precio"] * cantidad, 2)
            monto += subtotal
            detalles.append(
                {
                    "id": detalle_id,
                    "pedido_id": pedido_id,
                    "producto_id": producto["id"],
                    "cantidad": cantidad,
                    "precio_unitario": producto["precio"],
                    "subtotal": subtotal,
                    "created_at": created,
                    "updated_at": created,
                }
            )
        monto = round(monto, 2)

        pedido = {
            "id": pedido_id,
            "comprador_id": compradores[int(len(compradores) * rng.random() ** 1.5)]["id"],
            "vendedor_id": vendedor["id"],
            "canal": rng.choices(CANALES, weights=[55, 45])[0],
            "monto": monto,
            "fecha_pedido": created,
            "created_at": created,
        }
        pedido["estado"], updated, envio = _advance_order(rng, created, end, vendedor)
        pedido["updated_at"] = updated
        pedido.update(envio)
        pedidos.append(pedido)
        pagos.append(_payment_for(rng, pedido))
    return pedidos, detalles, pagos


def _advance_order(rng: random.Random, created: datetime, end: datetime, vendedor: dict):
    """Derive state, last-update time and shipment plan relative to the reference date."""
    if rng.random() < 0.06:
        return "cancelado", (created + timedelta(hours=rng.uniform(0.1, 6))).replace(microsecond=0), {}
    envio = plan_envio(rng, created, vendedor)
    if envio["_despacho"] >= end:
        if (end - created) < timedelta(hours=48) and rng.random() < 0.2:
            return "pendiente", created, {}
        return "pagado", created + timedelta(minutes=5), {}
    if envio["_entrega"] >= end:
        envio["_entrega"] = None
        return "enviado", envio["_despacho"], envio
    return "entregado", envio["_entrega"], envio


def _payment_for(rng: random.Random, pedido: dict) -> dict:
    estado_pedido = pedido["estado"]
    if estado_pedido == "pendiente":
        estado, fecha = "pendiente", None
    elif estado_pedido == "cancelado":
        estado = rng.choices(["rechazado", "reembolsado"], weights=[60, 40])[0]
        fecha = pedido["created_at"] + timedelta(seconds=rng.randint(10, 1200))
    else:
        estado = "aprobado"
        fecha = pedido["created_at"] + timedelta(seconds=rng.randint(10, 1200))
    return {
        "id": pedido["id"],
        "pedido_id": pedido["id"],
        "metodo": rng.choices(METODOS_PAGO, weights=[60, 30, 10])[0],
        "estado": estado,
        "monto": pedido["monto"],  # copied before dirty injection
        "fecha_pago": fecha,
        "created_at": pedido["created_at"],
        "updated_at": fecha or pedido["created_at"],
    }


def generate_relational(cfg: Config) -> dict[str, list[dict]]:
    """All OLTP tables, with the configured dirty records injected."""
    categorias = generate_categorias(cfg)
    vendedores = generate_vendedores(cfg)
    compradores = generate_compradores(cfg)
    productos = generate_productos(cfg, categorias, vendedores)
    pedidos, detalles, pagos = generate_ventas(cfg, compradores, productos, vendedores)

    corrupt_monto(pedidos, rng_for(cfg, "dirty:monto"), cfg.dirty_monto_invalido)
    corrupt_correo(compradores, rng_for(cfg, "dirty:correo"), cfg.dirty_correo_invalido)
    corrupt_canal(pedidos, rng_for(cfg, "dirty:canal"), cfg.dirty_canal_inconsistente)

    return {
        "categorias": categorias,
        "vendedores": vendedores,
        "compradores": compradores,
        "productos": productos,
        "pedidos": pedidos,
        "detalle_pedido": detalles,
        "pagos": pagos,
    }
