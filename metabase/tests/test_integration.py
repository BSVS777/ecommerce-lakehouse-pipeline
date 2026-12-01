"""End to end against the running stack: every card executes as `bi_lector`, the provisioning is
idempotent, the filters are wired and the results answer the three decision questions."""
import pytest

from metabase import definitions, export, provision

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("warehouse_ready")]


def run_sql(connection, sql, values=None):
    with connection.cursor() as cur:
        cur.execute(definitions.render_sql(sql, values or {}))
        return [column.name for column in cur.description], cur.fetchall()


def first_value(connection, defs, parameter):
    card = defs.cards[parameter["values_from"]]
    _, rows = run_sql(connection, card["sql"])
    return rows[0][0]


# --- the SQL of every card, as the read-only role ---------------------------------------------------

@pytest.mark.parametrize("key", definitions.load().cards)
def test_card_sql_runs_as_bi_lector_without_filters(bi_connection, defs, key):
    _, rows = run_sql(bi_connection, defs.cards[key]["sql"])
    assert rows, f"{key} returned no rows"


@pytest.mark.parametrize("key", definitions.load().cards)
def test_card_sql_runs_with_every_filter_set(bi_connection, defs, key):
    values = {p["id"]: first_value(bi_connection, defs, p) for p in defs.dashboard["parameters"]}
    run_sql(bi_connection, defs.cards[key]["sql"], values)  # must execute; it may legitimately be empty


def test_bi_lector_cannot_write(bi_connection):
    import psycopg2

    with bi_connection.cursor() as cur:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("DELETE FROM dw.fact_despachos")


# --- the questions are answered -------------------------------------------------------------------------

def test_question_1_funnel_has_four_decreasing_stages_and_a_biggest_drop(bi_connection, defs):
    columns, rows = run_sql(bi_connection, defs.cards["embudo"]["sql"])
    values = [row[1] for row in rows]
    assert len(rows) == 4
    assert values == sorted(values, reverse=True) and values[0] > 0
    _, drops = run_sql(bi_connection, defs.cards["abandono_etapas"]["sql"])
    assert len(drops) == 3 and all(0 <= row[2] <= 100 for row in drops)


def test_question_2_lists_products_with_many_visits_and_few_sales(bi_connection, defs):
    columns, rows = run_sql(bi_connection, defs.cards["productos_visitas_sin_ventas"]["sql"])
    assert rows
    by = {name: [row[i] for row in rows] for i, name in enumerate(columns)}
    assert by["Unidades por 100 visitas"] == sorted(by["Unidades por 100 visitas"])
    _, overall = run_sql(bi_connection, "SELECT round(100.0 * sum(unidades) / sum(visitas), 2) FROM dw.fact_actividad_producto")
    assert max(by["Unidades por 100 visitas"]) < float(overall[0][0]), "the listed products must convert below the average"


def test_question_3_sellers_are_ordered_by_slowest_average_dispatch(bi_connection, defs):
    columns, rows = run_sql(bi_connection, defs.cards["vendedores_lentos"]["sql"])
    assert rows
    hours = [row[columns.index("Horas promedio hasta despacho")] for row in rows]
    assert hours == sorted(hours, reverse=True)
    assert all(row[columns.index("Pedidos despachados")] >= 10 for row in rows)
    _, overall = run_sql(bi_connection, "SELECT round(sum(horas_despacho) / sum(despachos), 2) FROM dw.fact_despachos")
    assert hours[0] > float(overall[0][0])


# --- Metabase itself -------------------------------------------------------------------------------------

def metabase_cards(mb, collection_id):
    return {c["name"]: c for c in mb.get("/api/card") if c.get("collection_id") == collection_id}


def test_metabase_connects_to_dw_as_the_read_only_role(mb, config):
    databases = [d for d in mb.get("/api/database")["data"] if d["engine"] == "postgres"]
    (dw,) = [d for d in databases if d["details"]["dbname"] == config.dw_name]
    assert dw["details"]["user"] == config.bi_user == "bi_lector"


def test_provisioning_twice_keeps_the_same_ids_and_counts(mb, config, defs):
    def state():
        collection = next(c for c in mb.get("/api/collection") if c["name"] == defs.dashboard["collection"])
        dashboards = [d for d in mb.get("/api/dashboard") if d["name"] == defs.dashboard["name"]]
        assert len(dashboards) == 1
        full = mb.get(f"/api/dashboard/{dashboards[0]['id']}")
        return {
            "collection": collection["id"],
            "cards": {name: card["id"] for name, card in metabase_cards(mb, collection["id"]).items()},
            "dashboard": dashboards[0]["id"],
            "dashcards": sorted(dc["id"] for dc in full["dashcards"]),
            "databases": sorted(d["id"] for d in mb.get("/api/database")["data"] if d["engine"] == "postgres"),
        }

    first = state()
    provision.run(mb, config, defs, log=lambda message: None)
    provision.run(mb, config, defs, log=lambda message: None)
    assert state() == first
    assert len(first["cards"]) == len(defs.cards)


def test_dashboard_filters_are_wired_in_metabase(mb, defs):
    (dashboard,) = [d for d in mb.get("/api/dashboard") if d["name"] == defs.dashboard["name"]]
    full = mb.get(f"/api/dashboard/{dashboard['id']}")
    assert len(full["parameters"]) >= 2
    wired = {m["parameter_id"] for dc in full["dashcards"] for m in dc["parameter_mappings"]}
    assert {p["id"] for p in full["parameters"]} <= wired
    assert len([dc for dc in full["dashcards"] if dc["card_id"]]) >= 5


def dashcard_query(mb, dashboard, dashcard, parameters=None):
    return mb.post(f"/api/dashboard/{dashboard['id']}/dashcard/{dashcard['id']}/card/{dashcard['card_id']}/query",
                   json={"parameters": parameters or []})


def test_every_card_runs_in_metabase_and_a_filter_changes_the_result(mb, defs, bi_connection):
    (dashboard,) = [d for d in mb.get("/api/dashboard") if d["name"] == defs.dashboard["name"]]
    full = mb.get(f"/api/dashboard/{dashboard['id']}")
    category = first_value(bi_connection, defs, next(p for p in defs.dashboard["parameters"] if p["id"] == "categoria"))
    for dashcard in (dc for dc in full["dashcards"] if dc["card_id"]):
        result = dashcard_query(mb, full, dashcard)
        assert result["status"] == "completed", result.get("error")
        assert result["data"]["rows"], dashcard["card"]["name"]
    funnel = next(dc for dc in full["dashcards"] if dc["card_id"] and dc["card"]["name"] == defs.cards["embudo"]["name"])
    mapping = next(m for m in funnel["parameter_mappings"] if m["parameter_id"] == "categoria")
    filtered = dashcard_query(mb, full, funnel, [{"id": "categoria", "type": "string/=", "value": [category],
                                                  "target": mapping["target"]}])
    assert filtered["status"] == "completed", filtered.get("error")
    unfiltered = dashcard_query(mb, full, funnel)
    assert 0 < filtered["data"]["rows"][0][1] < unfiltered["data"]["rows"][0][1]


def test_the_export_matches_the_versioned_definitions_and_the_committed_file(mb, defs):
    live = export.build_export(mb, defs.dashboard["name"])
    assert live["dashboard"]["name"] == defs.dashboard["name"]
    assert {c["name"] for c in live["cards"]} == {c["name"] for c in defs.cards.values()}
    for card in live["cards"]:
        source = next(c for c in defs.cards.values() if c["name"] == card["name"])
        assert card["sql"].strip() == source["sql"].strip()
        assert card["display"] == source["display"]
    assert len(live["dashboard"]["parameters"]) == len(defs.dashboard["parameters"])
    assert export.EXPORT_FILE.read_text(encoding="utf-8") == export.to_json(live), \
        "the committed export is out of date: run `docker compose run --rm metabase-export`"
