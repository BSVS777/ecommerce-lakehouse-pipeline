"""Tests of the OLAP cube objects (dw/sql/cube.sql): static checks of the SQL file and
integration tests against a loaded warehouse (PostgreSQL)."""
import pytest

from dw import cube, db, run

VIEW_ROLLUP = "v_cubo_ventas_rollup"
VIEW_CUBE = "v_cubo_embudo_cube"
MATVIEW = "mv_despachos_mes"
VIEW_DESPACHOS = "v_despachos_rollup"
OBJECTS = (VIEW_ROLLUP, VIEW_CUBE, MATVIEW, VIEW_DESPACHOS)


# --- static: the SQL file itself (no database) -------------------------------------------------------

def sql_text() -> str:
    return (db.SQL_DIR / "cube.sql").read_text(encoding="utf-8")


def test_cube_sql_uses_rollup_cube_grouping_and_a_materialized_view():
    sql = sql_text().upper()
    for needle in ("GROUP BY ROLLUP", "GROUP BY CUBE", "GROUPING(", "CREATE MATERIALIZED VIEW IF NOT EXISTS",
                   "CREATE UNIQUE INDEX IF NOT EXISTS"):
        assert needle in sql, needle


def test_cube_sql_is_written_to_be_applied_repeatedly():
    sql = sql_text().upper()
    assert "CREATE VIEW " not in sql.replace("CREATE OR REPLACE VIEW", "")
    assert "CREATE MATERIALIZED VIEW " not in sql.replace("CREATE MATERIALIZED VIEW IF NOT EXISTS", "")
    assert "DROP " not in sql


# --- integration -------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def cube_ready(loaded_warehouse):
    return cube.refresh_cube()


def scalar(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        value = cur.fetchone()[0]
    conn.rollback()
    return value


def rows(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        found = cur.fetchall()
    conn.rollback()
    return found


@pytest.mark.integration
def test_cube_objects_exist_and_the_matview_has_a_unique_index(cube_ready, conn):
    views = {r[0] for r in rows(conn, "SELECT viewname FROM pg_views WHERE schemaname = 'dw'")}
    matviews = {r[0] for r in rows(conn, "SELECT matviewname FROM pg_matviews WHERE schemaname = 'dw'")}
    assert {VIEW_ROLLUP, VIEW_CUBE, VIEW_DESPACHOS} <= views
    assert MATVIEW in matviews
    unique = rows(conn, "SELECT indexdef FROM pg_indexes WHERE schemaname = 'dw' AND tablename = %s "
                        "AND indexdef LIKE 'CREATE UNIQUE%%'", (MATVIEW,))
    assert unique, "REFRESH ... CONCURRENTLY needs a unique index"


@pytest.mark.integration
def test_refresh_cube_reports_the_rows_of_every_object(cube_ready):
    assert set(cube_ready) == set(OBJECTS)
    assert all(count > 0 for count in cube_ready.values()), cube_ready


@pytest.mark.integration
def test_cube_can_be_applied_and_refreshed_repeatedly(cube_ready):
    assert cube.refresh_cube() == cube.refresh_cube() == cube_ready


@pytest.mark.integration
def test_cube_views_do_not_expose_a_measure_called_pedidos(cube_ready, conn):
    """`pedidos` is not additive across products (D-24); the cube names the additive count differently."""
    for view in (VIEW_ROLLUP, VIEW_CUBE, VIEW_DESPACHOS, MATVIEW):
        columns = {r[0] for r in rows(conn, "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass "
                                            "AND attnum > 0 AND NOT attisdropped", (f"dw.{view}",))}
        assert "pedidos" not in columns, view
    assert "pedidos_producto" in {r[0] for r in rows(
        conn, "SELECT attname FROM pg_attribute WHERE attrelid = 'dw.v_cubo_ventas_rollup'::regclass")}


# --- ROLLUP: time hierarchy x category ---------------------------------------------------------------

@pytest.mark.integration
def test_rollup_grand_total_equals_the_fact_totals(cube_ready, conn):
    total = rows(conn, f"SELECT monto, unidades, pedidos_producto FROM dw.{VIEW_ROLLUP} "
                       "WHERE nivel_tiempo = 'total' AND nivel_categoria = 'total'")
    assert len(total) == 1
    expected = rows(conn, "SELECT sum(monto), sum(unidades), sum(pedidos) FROM dw.fact_actividad_producto")[0]
    assert total[0] == expected


@pytest.mark.integration
def test_rollup_has_one_row_per_level_combination_with_consistent_labels(cube_ready, conn):
    levels = rows(conn, f"SELECT DISTINCT nivel_tiempo, nivel_categoria FROM dw.{VIEW_ROLLUP}")
    assert set(levels) == {(t, c) for t in ("total", "anio", "mes", "dia") for c in ("total", "categoria")}
    # a column is NULL exactly when its level has been rolled up
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_ROLLUP} WHERE (nivel_tiempo = 'dia') <> (fecha IS NOT NULL)") == 0
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_ROLLUP} WHERE (nivel_tiempo IN ('dia', 'mes')) <> (anio_mes IS NOT NULL)") == 0
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_ROLLUP} WHERE (nivel_tiempo = 'total') <> (anio IS NULL)") == 0
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_ROLLUP} WHERE (nivel_categoria = 'categoria') <> (categoria IS NOT NULL)") == 0


@pytest.mark.integration
def test_rollup_every_level_adds_up_to_the_grand_total(cube_ready, conn):
    total = scalar(conn, f"SELECT monto FROM dw.{VIEW_ROLLUP} WHERE nivel_tiempo = 'total' AND nivel_categoria = 'total'")
    for level_time, level_cat in [("dia", "categoria"), ("mes", "categoria"), ("anio", "categoria"),
                                  ("total", "categoria"), ("dia", "total"), ("mes", "total"), ("anio", "total")]:
        found = scalar(conn, f"SELECT sum(monto) FROM dw.{VIEW_ROLLUP} WHERE nivel_tiempo = %s AND nivel_categoria = %s",
                       (level_time, level_cat))
        assert found == total, (level_time, level_cat)


@pytest.mark.integration
def test_rollup_month_subtotal_equals_the_sum_of_its_days_per_category(cube_ready, conn):
    mismatches = rows(conn, f"""
        SELECT m.anio_mes, m.categoria, m.unidades, d.unidades
        FROM dw.{VIEW_ROLLUP} m
        JOIN (SELECT anio_mes, categoria, sum(unidades) AS unidades
              FROM dw.{VIEW_ROLLUP} WHERE nivel_tiempo = 'dia' AND nivel_categoria = 'categoria'
              GROUP BY anio_mes, categoria) d USING (anio_mes, categoria)
        WHERE m.nivel_tiempo = 'mes' AND m.nivel_categoria = 'categoria' AND m.unidades <> d.unidades""")
    assert mismatches == []
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_ROLLUP} WHERE nivel_tiempo = 'mes' AND nivel_categoria = 'categoria'") > 0


@pytest.mark.integration
def test_rollup_category_subtotal_matches_the_fact_joined_to_the_dimension(cube_ready, conn):
    expected = dict(rows(conn, "SELECT p.categoria, sum(f.monto) FROM dw.fact_actividad_producto f "
                               "JOIN dw.dim_producto p USING (producto_sk) GROUP BY p.categoria"))
    found = dict(rows(conn, f"SELECT categoria, monto FROM dw.{VIEW_ROLLUP} "
                            "WHERE nivel_tiempo = 'total' AND nivel_categoria = 'categoria'"))
    assert found == expected


# --- CUBE: channel x category ------------------------------------------------------------------------

FUNNEL = ("visitas", "agregados_carrito", "checkouts", "compras_click")


@pytest.mark.integration
def test_cube_has_the_four_grouping_levels(cube_ready, conn):
    levels = {r[0] for r in rows(conn, f"SELECT DISTINCT nivel FROM dw.{VIEW_CUBE}")}
    assert levels == {"canal_categoria", "canal", "categoria", "total"}
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_CUBE} WHERE (nivel IN ('canal_categoria', 'canal')) <> (canal IS NOT NULL)") == 0
    assert scalar(conn, f"SELECT count(*) FROM dw.{VIEW_CUBE} WHERE (nivel IN ('canal_categoria', 'categoria')) <> (categoria IS NOT NULL)") == 0


@pytest.mark.integration
def test_cube_grand_total_and_every_level_equal_the_fact(cube_ready, conn):
    expected = rows(conn, "SELECT sum(visitas), sum(agregados_carrito), sum(checkouts), sum(compras_click) "
                          "FROM dw.fact_actividad_producto")[0]
    for nivel in ("total",):
        assert rows(conn, f"SELECT {', '.join(FUNNEL)} FROM dw.{VIEW_CUBE} WHERE nivel = %s", (nivel,))[0] == expected
    for nivel in ("canal_categoria", "canal", "categoria"):
        found = rows(conn, f"SELECT sum(visitas), sum(agregados_carrito), sum(checkouts), sum(compras_click) "
                           f"FROM dw.{VIEW_CUBE} WHERE nivel = %s", (nivel,))[0]
        assert found == expected, nivel


@pytest.mark.integration
def test_cube_channel_subtotal_equals_its_channel_category_cells(cube_ready, conn):
    mismatches = rows(conn, f"""
        SELECT s.canal FROM dw.{VIEW_CUBE} s
        JOIN (SELECT canal, sum(visitas) AS visitas, sum(compras_click) AS compras
              FROM dw.{VIEW_CUBE} WHERE nivel = 'canal_categoria' GROUP BY canal) c USING (canal)
        WHERE s.nivel = 'canal' AND (s.visitas <> c.visitas OR s.compras_click <> c.compras)""")
    assert mismatches == []


@pytest.mark.integration
def test_cube_conversion_rates_are_ratios_of_sums_not_averages_of_rates(cube_ready, conn):
    visitas, carrito, compras, rate_cart, rate_buy = rows(
        conn, f"SELECT visitas, agregados_carrito, compras_click, tasa_visita_carrito, tasa_visita_compra "
              f"FROM dw.{VIEW_CUBE} WHERE nivel = 'total'")[0]
    assert float(rate_cart) == pytest.approx(carrito / visitas, abs=1e-4)
    assert float(rate_buy) == pytest.approx(compras / visitas, abs=1e-4)


# --- materialized view: dispatch performance ---------------------------------------------------------

@pytest.mark.integration
def test_matview_matches_the_dispatch_fact(cube_ready, conn):
    expected = rows(conn, "SELECT count(*), sum(entregas), sum(horas_despacho), sum(horas_entrega) FROM dw.fact_despachos")[0]
    found = rows(conn, f"SELECT sum(despachos), sum(entregas), sum(horas_despacho), sum(horas_entrega) FROM dw.{MATVIEW}")[0]
    assert found == expected


@pytest.mark.integration
def test_matview_average_dispatch_time_is_sum_of_hours_over_sum_of_dispatches(cube_ready, conn):
    wrong = rows(conn, f"SELECT anio_mes, mensajeria, vendedor FROM dw.{MATVIEW} "
                       "WHERE abs(horas_despacho_promedio - round(horas_despacho / despachos, 2)) > 0.005")
    assert wrong == []
    grand = rows(conn, f"SELECT despachos, horas_despacho, horas_despacho_promedio FROM dw.{VIEW_DESPACHOS} WHERE nivel = 'total'")[0]
    assert float(grand[2]) == pytest.approx(float(grand[1]) / grand[0], abs=0.01)


@pytest.mark.integration
def test_despachos_rollup_levels_add_up(cube_ready, conn):
    total = scalar(conn, f"SELECT despachos FROM dw.{VIEW_DESPACHOS} WHERE nivel = 'total'")
    assert total == scalar(conn, "SELECT count(*) FROM dw.fact_despachos")
    for nivel in ("mes", "mes_mensajeria"):
        assert scalar(conn, f"SELECT sum(despachos) FROM dw.{VIEW_DESPACHOS} WHERE nivel = %s", (nivel,)) == total, nivel


@pytest.mark.integration
def test_matview_refresh_is_idempotent(cube_ready, conn):
    def snapshot():
        return rows(conn, f"SELECT count(*), md5(string_agg(t::text, '|' ORDER BY anio_mes, mensajeria_sk, vendedor_sk)) "
                          f"FROM dw.{MATVIEW} t")[0]
    before = snapshot()
    cube.refresh_cube()
    cube.refresh_cube()
    assert snapshot() == before


@pytest.mark.integration
def test_matview_is_stale_until_refreshed_and_the_refresh_follows_the_facts(cube_ready, conn):
    """Deleting a fact row changes nothing in the materialized view until it is refreshed;
    a refresh then follows the fact. Everything is rolled back at the end."""
    count = f"SELECT sum(despachos) FROM dw.{MATVIEW}"
    with conn.cursor() as cur:
        cur.execute(count)
        before = cur.fetchone()[0]
        cur.execute("DELETE FROM dw.fact_despachos WHERE pedido_id = (SELECT min(pedido_id) FROM dw.fact_despachos)")
        cur.execute(count)
        assert cur.fetchone()[0] == before
        cur.execute(f"REFRESH MATERIALIZED VIEW dw.{MATVIEW}")
        cur.execute(count)
        assert cur.fetchone()[0] == before - 1
    conn.rollback()
    assert scalar(conn, count) == before


# --- command line ------------------------------------------------------------------------------------

@pytest.mark.integration
def test_cli_cube_command_builds_the_cube_and_prints_the_row_counts(loaded_warehouse, capsys):
    assert run.main(["cube"]) == 0
    out = capsys.readouterr().out
    for name in OBJECTS:
        assert name in out
