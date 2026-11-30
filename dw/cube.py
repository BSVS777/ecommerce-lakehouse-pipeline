"""OLAP cube objects on top of the star schema: views with ROLLUP / CUBE and a materialized view.

`refresh_cube` is what the last task of the Airflow DAG and `python -m dw.run cube` call. The SQL
lives in dw/sql/cube.sql (docs/decisions.md D-27, D-28).
"""
from __future__ import annotations

from . import db

# objects created by cube.sql, in creation order; the materialized ones are refreshed
OBJECTS = ("v_cubo_ventas_rollup", "v_cubo_embudo_cube", "mv_despachos_mes", "v_despachos_rollup")
MATERIALIZED_VIEWS = ("mv_despachos_mes",)


def apply_cube_sql(conn) -> None:
    """Create the cube objects that are missing (and replace the views). Needs the star schema."""
    with conn.cursor() as cur:
        cur.execute((db.SQL_DIR / "cube.sql").read_text(encoding="utf-8"))
    conn.commit()


def refresh_cube(conn=None) -> dict:
    """Make sure the star schema and the cube objects exist, refresh the materialized views and return
    {object: row count}. The refresh is CONCURRENTLY, so readers (Metabase) are never blocked; it has to
    run outside a transaction block, hence the autocommit connection."""
    own = conn is None
    connection = db.connect() if own else conn
    try:
        db.run_ddl(connection)
        apply_cube_sql(connection)
        previous = connection.autocommit
        connection.autocommit = True
        try:
            with connection.cursor() as cur:
                for view in MATERIALIZED_VIEWS:
                    cur.execute(f"REFRESH MATERIALIZED VIEW CONCURRENTLY dw.{view}")
        finally:
            connection.autocommit = previous
        counts = {}
        with connection.cursor() as cur:
            for name in OBJECTS:
                cur.execute(f"SELECT count(*) FROM dw.{name}")
                counts[name] = cur.fetchone()[0]
        connection.rollback()
        return counts
    finally:
        if own:
            connection.close()
