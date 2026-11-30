import re
from collections import Counter
from dataclasses import replace
from datetime import datetime, time, timedelta
from statistics import mean

import pytest

from relational import generate_relational

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TABLES = ["categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos"]


@pytest.fixture(scope="module")
def data(small_config):
    return generate_relational(small_config)


def test_same_seed_produces_identical_data(small_config, data):
    assert generate_relational(small_config) == data


def test_different_seed_produces_different_data(small_config, data):
    other = generate_relational(replace(small_config, seed=small_config.seed + 1))
    assert other["pedidos"] != data["pedidos"]
    assert other["compradores"] != data["compradores"]


def test_table_sizes_follow_config(small_config, data):
    assert len(data["categorias"]) == small_config.n_categorias
    assert len(data["vendedores"]) == small_config.n_vendedores
    assert len(data["compradores"]) == small_config.n_compradores
    assert len(data["productos"]) == small_config.n_productos
    assert len(data["pedidos"]) == small_config.n_pedidos
    assert len(data["detalle_pedido"]) >= len(data["pedidos"])
    assert len(data["pagos"]) == len(data["pedidos"])


@pytest.mark.parametrize("table", TABLES)
def test_every_table_has_unique_pk_and_audit_columns(data, table):
    rows = data[table]
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    for r in rows:
        assert r["created_at"] is not None and r["updated_at"] is not None
        assert r["updated_at"] >= r["created_at"]


def test_referential_integrity(data):
    ids = {t: {r["id"] for r in data[t]} for t in TABLES}
    assert all(p["vendedor_id"] in ids["vendedores"] for p in data["productos"])
    assert all(p["categoria_id"] in ids["categorias"] for p in data["productos"])
    assert all(p["comprador_id"] in ids["compradores"] for p in data["pedidos"])
    assert all(p["vendedor_id"] in ids["vendedores"] for p in data["pedidos"])
    assert all(d["pedido_id"] in ids["pedidos"] for d in data["detalle_pedido"])
    assert all(d["producto_id"] in ids["productos"] for d in data["detalle_pedido"])
    assert all(p["pedido_id"] in ids["pedidos"] for p in data["pagos"])


def test_order_lines_belong_to_the_orders_seller(data):
    seller_of = {p["id"]: p["vendedor_id"] for p in data["productos"]}
    order_seller = {o["id"]: o["vendedor_id"] for o in data["pedidos"]}
    assert all(seller_of[d["producto_id"]] == order_seller[d["pedido_id"]] for d in data["detalle_pedido"])


def test_every_order_has_at_least_one_line_and_exactly_one_payment(data):
    with_lines = {d["pedido_id"] for d in data["detalle_pedido"]}
    paid = Counter(p["pedido_id"] for p in data["pagos"])
    assert with_lines == {o["id"] for o in data["pedidos"]}
    assert set(paid.values()) == {1}


def test_pagos_never_hold_payment_credentials(data):
    allowed = {"id", "pedido_id", "metodo", "estado", "monto", "fecha_pago", "created_at", "updated_at"}
    forbidden_fragments = ("card", "cvv", "cvc", "numero", "token", "expir", "titular", "pan")
    for pago in data["pagos"]:
        assert set(pago) <= allowed
        assert not any(fragment in key.lower() for key in pago for fragment in forbidden_fragments)
    assert {p["metodo"] for p in data["pagos"]} <= {"tarjeta", "sinpe", "transferencia"}


def test_clean_order_amount_matches_its_lines(data, small_config):
    lines = Counter()
    for d in data["detalle_pedido"]:
        lines[d["pedido_id"]] += d["subtotal"]
    clean = [o for o in data["pedidos"] if o["monto"] > 0]
    assert len(clean) == len(data["pedidos"]) - small_config.dirty_monto_invalido
    assert all(abs(o["monto"] - lines[o["id"]]) < 0.01 for o in clean)


def test_dirty_records_are_injected_with_configured_counts(data, small_config):
    assert sum(1 for o in data["pedidos"] if o["monto"] <= 0) == small_config.dirty_monto_invalido
    bad_emails = [c for c in data["compradores"] if not EMAIL_RE.match(c["correo"])]
    assert len(bad_emails) == small_config.dirty_correo_invalido
    dirty_canal = [o for o in data["pedidos"] if o["canal"] not in ("web", "app")]
    assert len(dirty_canal) == small_config.dirty_canal_inconsistente
    # Dirty channels are recoverable by trim + lower, which is what the quality rule will do.
    assert all(o["canal"].strip().lower() in ("web", "app") for o in data["pedidos"])


def test_no_dirty_records_when_counts_are_zero(small_config):
    clean_cfg = replace(
        small_config,
        dirty_monto_invalido=0,
        dirty_correo_invalido=0,
        dirty_canal_inconsistente=0,
    )
    clean = generate_relational(clean_cfg)
    assert all(o["monto"] > 0 for o in clean["pedidos"])
    assert all(EMAIL_RE.match(c["correo"]) for c in clean["compradores"])
    assert all(o["canal"] in ("web", "app") for o in clean["pedidos"])


def test_orders_fall_inside_the_configured_window(data, small_config):
    end = datetime.combine(small_config.reference_date, time.min)
    start = end - timedelta(days=small_config.window_days)
    assert all(start <= o["fecha_pedido"] < end for o in data["pedidos"])


def test_high_views_low_sales_products_sell_little(data):
    flagged = {p["id"] for p in data["productos"] if p["_baja_conversion"]}
    assert len(flagged) == 4
    sold = Counter(d["producto_id"] for d in data["detalle_pedido"])
    others = [sold[p["id"]] for p in data["productos"] if p["id"] not in flagged]
    assert mean(sold[i] for i in flagged) < mean(others) / 3
    popularity = [p["_popularidad"] for p in data["productos"] if p["id"] not in flagged]
    assert all(p["_popularidad"] > mean(popularity) for p in data["productos"] if p["_baja_conversion"])


def test_some_sellers_are_systematically_slow(data, small_config):
    slow = [v for v in data["vendedores"] if v["_lento"]]
    fast = [v for v in data["vendedores"] if not v["_lento"]]
    assert len(slow) == small_config.n_vendedores_lentos
    assert min(v["_horas_despacho"] for v in slow) > max(v["_horas_despacho"] for v in fast)


def test_states_are_consistent_between_orders_and_payments(data):
    valid = {"pendiente", "pagado", "enviado", "entregado", "cancelado"}
    assert {o["estado"] for o in data["pedidos"]} <= valid
    pago_of = {p["pedido_id"]: p["estado"] for p in data["pagos"]}
    for o in data["pedidos"]:
        if o["estado"] in ("pagado", "enviado", "entregado"):
            assert pago_of[o["id"]] == "aprobado"
        if o["estado"] == "pendiente":
            assert pago_of[o["id"]] == "pendiente"
