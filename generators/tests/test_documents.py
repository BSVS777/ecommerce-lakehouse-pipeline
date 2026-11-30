from collections import Counter
from dataclasses import replace

import pytest

from documents import generate_catalogo, generate_resenas
from relational import generate_relational


@pytest.fixture(scope="module")
def rel(small_config):
    return generate_relational(small_config)


@pytest.fixture(scope="module")
def catalogo(small_config, rel):
    return generate_catalogo(small_config, rel["categorias"], rel["productos"])


@pytest.fixture(scope="module")
def resenas(small_config, rel):
    return generate_resenas(small_config, rel["productos"], rel["pedidos"], rel["detalle_pedido"])


def test_catalog_has_one_document_per_product(rel, catalogo):
    assert [d["_id"] for d in catalogo] == [p["id"] for p in rel["productos"]]
    assert all(d["producto_id"] == d["_id"] for d in catalogo)


def test_catalog_attributes_vary_by_category(catalogo):
    by_category = {}
    for doc in catalogo:
        by_category.setdefault(doc["categoria"], set()).update(doc["atributos"])
    assert "talla" in by_category["Ropa"] and "ram_gb" not in by_category["Ropa"]
    assert {"ram_gb", "almacenamiento_gb"} <= by_category["Electronica"]
    assert by_category["Ropa"] != by_category["Electronica"]


def test_catalog_documents_are_consistent_with_oltp(rel, catalogo):
    category_name = {c["id"]: c["nombre"] for c in rel["categorias"]}
    for doc, producto in zip(catalogo, rel["productos"]):
        assert doc["nombre"] == producto["nombre"]
        assert doc["categoria"] == category_name[producto["categoria_id"]]


def test_reviews_follow_configuration_and_dirty_counts(small_config, resenas):
    assert len(resenas) == small_config.n_resenas
    invalid = [r for r in resenas if r["puntaje"] not in range(1, 6)]
    assert len(invalid) == small_config.dirty_resena_puntaje_invalido
    assert {r["puntaje"] for r in invalid} <= {0, 6}


def test_reviews_for_unknown_products_are_injected(small_config, rel, resenas):
    known = {p["id"] for p in rel["productos"]}
    orphans = [r for r in resenas if r["producto_id"] not in known]
    assert len(orphans) == small_config.dirty_resena_producto_inexistente


def test_clean_reviews_come_from_real_purchases(rel, resenas):
    known = {p["id"] for p in rel["productos"]}
    buyer_of = {o["id"]: o["comprador_id"] for o in rel["pedidos"]}
    purchased = {(buyer_of[d["pedido_id"]], d["producto_id"]) for d in rel["detalle_pedido"]}
    clean = [r for r in resenas if r["producto_id"] in known]
    assert all((r["comprador_id"], r["producto_id"]) in purchased for r in clean)
    assert Counter(r["_id"] for r in resenas).most_common(1)[0][1] == 1


def test_reviews_are_deterministic_and_seed_dependent(small_config, rel, resenas):
    again = generate_resenas(small_config, rel["productos"], rel["pedidos"], rel["detalle_pedido"])
    assert again == resenas
    other = generate_resenas(
        replace(small_config, seed=small_config.seed + 1), rel["productos"], rel["pedidos"], rel["detalle_pedido"]
    )
    assert other != resenas


def test_reviews_are_dated_after_the_purchase(rel, resenas):
    created = {o["id"]: o["created_at"] for o in rel["pedidos"]}
    buyer_orders = {}
    for o in rel["pedidos"]:
        buyer_orders.setdefault(o["comprador_id"], []).append(o["created_at"])
    for r in resenas:
        assert r["fecha"] > min(buyer_orders[r["comprador_id"]])
    assert created  # sanity: fixture is populated
