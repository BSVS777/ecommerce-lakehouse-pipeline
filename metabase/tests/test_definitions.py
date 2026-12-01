"""The versioned dashboard definitions are complete and consistent (no running stack needed)."""
import re

import pytest

from metabase import definitions

# Everything a card may read: the star schema and the OLAP cube of the schema `dw` (docs/dw-model.md).
ALLOWED_RELATIONS = {
    "dw.dim_tiempo", "dw.dim_producto", "dw.dim_vendedor", "dw.dim_canal", "dw.dim_mensajeria",
    "dw.fact_actividad_producto", "dw.fact_despachos",
    "dw.v_cubo_ventas_rollup", "dw.v_cubo_embudo_cube", "dw.mv_despachos_mes", "dw.v_despachos_rollup",
}


@pytest.fixture(scope="module")
def defs():
    return definitions.load()


def charts(defs):
    return [defs.cards[key] for key in defs.layout_card_keys()]


def test_at_least_five_charts_with_suitable_types(defs):
    shown = charts(defs)
    assert len(shown) >= 5
    displays = {card["display"] for card in shown}
    assert {"funnel", "line", "bar"} <= displays
    assert displays <= {"funnel", "line", "bar", "row", "table", "scatter", "pie", "area"}


def test_at_least_two_filters_each_wired_to_a_card(defs):
    parameters = defs.dashboard["parameters"]
    assert len(parameters) >= 2
    wired = {mapping["parameter_id"] for mapping in defs.mappings()}
    for parameter in parameters:
        assert parameter["id"] in wired, f"filter {parameter['id']} is not wired to any card"
        assert parameter["type"] == "string/="
        assert definitions.is_values_card(defs.cards[parameter["values_from"]])


def test_mappings_point_at_dashboard_cards_and_declared_variables(defs):
    layout_keys = set(defs.layout_card_keys())
    parameter_ids = {p["id"] for p in defs.dashboard["parameters"]}
    for mapping in defs.mappings():
        assert mapping["card_key"] in layout_keys
        assert mapping["parameter_id"] in parameter_ids
        assert mapping["variable"] in defs.cards[mapping["card_key"]]["variables"]


def test_card_variables_match_the_sql(defs):
    parameter_ids = {p["id"] for p in defs.dashboard["parameters"]}
    for key, card in defs.cards.items():
        used = definitions.variables(card["sql"])
        assert used == set(card["variables"]), f"{key}: declared {card['variables']} but SQL uses {sorted(used)}"
        assert used <= parameter_ids, f"{key}: variable without a dashboard filter"


def test_names_are_unique_and_every_card_has_its_files(defs):
    names = [card["name"] for card in defs.cards.values()]
    assert len(names) == len(set(names))
    for key, card in defs.cards.items():
        assert card["sql"].strip(), key
        assert card["display"], key
        assert card["name"] and card["description"], key


def test_sql_reads_only_warehouse_objects(defs):
    for key, card in defs.cards.items():
        found = definitions.relations(card["sql"])
        assert found, f"{key}: no relation found"
        assert found <= ALLOWED_RELATIONS, f"{key}: reads {sorted(found - ALLOWED_RELATIONS)}"


def test_sql_respects_additivity_rules(defs):
    for key, card in defs.cards.items():
        # `pedidos` is not additive across products (D-24, D-28): the cube calls it pedidos_producto
        # and orders are counted as dispatched orders (despachos), never summed from the fact column.
        assert not re.search(r"\bpedidos\b", card["sql"]), f"{key}: uses the non-additive column pedidos"
        # an average of averages is wrong: stored *_promedio / tasa_* columns are not re-aggregated
        assert not re.search(r"(avg|sum)\(\s*(\w+\.)?(horas_\w+_promedio|tasa_\w+)\s*\)", card["sql"], re.I), key


def test_dispatch_counts_are_labelled_as_dispatched_orders(defs):
    for key, card in defs.cards.items():
        if re.search(r"\bdespachos\b", card["sql"]):
            assert "despachados" in card["sql"].lower(), f"{key}: despachos must be labelled as dispatched orders"


def test_every_decision_question_has_a_card(defs):
    questions = {card.get("question") for card in charts(defs)}
    assert {1, 2, 3} <= questions


def test_layout_positions_do_not_overlap(defs):
    grid = {}
    for item in defs.dashboard["layout"]:
        for row in range(item["row"], item["row"] + item["size_y"]):
            for col in range(item["col"], item["col"] + item["size_x"]):
                assert col < 24, item
                assert (row, col) not in grid, f"overlap at {(row, col)}"
                grid[(row, col)] = True


# --- render_sql: optional clauses of the native queries -------------------------------------------

SQL = "SELECT 1 FROM dw.dim_producto p WHERE 1 = 1 [[AND p.categoria = {{categoria}}]] [[AND p.activo = {{activo}}]]"


def test_render_drops_clauses_without_a_value():
    assert definitions.render_sql(SQL, {}) == "SELECT 1 FROM dw.dim_producto p WHERE 1 = 1  "


def test_render_keeps_clauses_with_a_value_and_quotes_it():
    rendered = definitions.render_sql(SQL, {"categoria": "O'Brien"})
    assert "AND p.categoria = 'O''Brien'" in rendered
    assert "activo" not in rendered


def test_relations_ignores_ctes_and_functions():
    sql = "WITH base AS (SELECT * FROM dw.fact_despachos) SELECT extract(epoch FROM now()) FROM base JOIN dw.dim_vendedor v ON true"
    assert definitions.relations(sql) == {"dw.fact_despachos", "dw.dim_vendedor"}
