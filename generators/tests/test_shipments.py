import csv
from dataclasses import replace
from statistics import mean

import pytest

from loaders import CSV_COLUMNS, write_csv
from relational import generate_relational
from shipments import generate_envios, generate_mensajerias


@pytest.fixture(scope="module")
def rel(small_config):
    return generate_relational(small_config)


@pytest.fixture(scope="module")
def envios(small_config, rel):
    return generate_envios(small_config, rel["pedidos"])


def test_one_shipment_per_dispatched_order(rel, envios):
    dispatched = {o["id"] for o in rel["pedidos"] if o["estado"] in ("enviado", "entregado")}
    assert {e["pedido_id"] for e in envios} == dispatched
    assert len(envios) == len(dispatched)


def test_shipment_columns_and_states(envios):
    assert set(envios[0]) == set(CSV_COLUMNS["envios"])
    assert {e["estado"] for e in envios} == {"en_transito", "entregado"}
    assert all((e["fecha_entrega"] is None) == (e["estado"] == "en_transito") for e in envios)


def test_couriers_are_referenced_consistently(small_config, envios):
    couriers = generate_mensajerias(small_config)
    assert set(couriers[0]) == set(CSV_COLUMNS["mensajerias"])
    assert {e["mensajeria_id"] for e in envios} <= {c["mensajeria_id"] for c in couriers}


def test_inverted_delivery_dates_are_injected(small_config, envios):
    inverted = [e for e in envios if e["fecha_entrega"] and e["fecha_entrega"] < e["fecha_despacho"]]
    assert len(inverted) == small_config.dirty_envio_fechas_invertidas


def test_slow_sellers_dispatch_later_than_the_rest(rel, envios):
    slow = {v["id"] for v in rel["vendedores"] if v["_lento"]}
    order = {o["id"]: o for o in rel["pedidos"]}
    slow_delays, other_delays = [], []
    for e in envios:
        pedido = order[e["pedido_id"]]
        hours = (e["fecha_despacho"] - pedido["fecha_pedido"]).total_seconds() / 3600
        (slow_delays if pedido["vendedor_id"] in slow else other_delays).append(hours)
    assert slow_delays and other_delays
    assert mean(slow_delays) > mean(other_delays) * 2


def test_shipments_are_deterministic_and_seed_dependent(small_config, rel, envios):
    assert generate_envios(small_config, rel["pedidos"]) == envios
    other = generate_relational(replace(small_config, seed=small_config.seed + 1))
    assert generate_envios(replace(small_config, seed=small_config.seed + 1), other["pedidos"]) != envios


def test_write_csv_outputs_header_rows_and_empty_for_none(tmp_path, envios):
    target = tmp_path / "envios.csv"
    write_csv(target, envios, CSV_COLUMNS["envios"])
    with target.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == CSV_COLUMNS["envios"]
    assert len(rows) == len(envios)
    in_transit = [r for r in rows if r["estado"] == "en_transito"]
    assert in_transit and all(r["fecha_entrega"] == "" for r in in_transit)
    assert rows[0]["fecha_despacho"].startswith("2026-")
