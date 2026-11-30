"""Validation of the warehouse against the curated zone.

The expected values are computed again from the curated Parquet with plain
pandas (not with the loader's own transformations), and compared with what the
tables hold. Any difference makes `validate()` return `ok = False`; the CLI then
exits with status 1 (docs/dw-model.md, "Validation").
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd

from . import db, model, source

TOLERANCE = 0.01  # euros / hours: sums of values rounded to 2 decimals


def report_key(run_date: str) -> str:
    return f"reports/dw/fecha={run_date}/validation.json"


def _check(name: str, expected, actual, tolerance: float = 0, info: bool = False) -> dict:
    """One comparison. Amounts and hours (tolerance > 0) are compared to the cent; counts exactly.
    An `info` check is reported but never fails the validation."""
    if tolerance:
        expected, actual = round(float(expected), 2), round(float(actual), 2)
        matches = abs(actual - expected) <= tolerance
    else:
        expected, actual = int(expected), int(actual)
        matches = actual == expected
    return {"name": name, "expected": expected, "actual": actual, "ok": matches or info, "info": info}


def _scalar(conn, sql: str):
    with conn.cursor() as cur:
        cur.execute(sql)
        value = cur.fetchone()[0]
    return 0 if value is None else value


def _expected_activity_rows(frames: dict) -> int:
    """Distinct (day, product, channel) of clickstream events and order lines, products that
    are not in the catalogue counted as one (they all become the unknown member)."""
    known = set(frames["productos"]["id"].astype(int))

    def keyed(fecha, producto, canal):
        product = producto.astype(int).where(producto.astype(int).isin(known), -1)
        return pd.DataFrame({"fecha": fecha.to_numpy(), "producto": product.to_numpy(), "canal": canal.to_numpy()})

    clicks = frames["clickstream"]
    lines = frames["detalle_pedido"].merge(
        frames["pedidos"][["id", "canal", "fecha_pedido"]].rename(columns={"id": "pedido_id"}), on="pedido_id")
    both = pd.concat([
        keyed(pd.to_datetime(clicks["ts"]).dt.date, clicks["producto_id"], clicks["canal"]),
        keyed(pd.to_datetime(lines["fecha_pedido"]).dt.date, lines["producto_id"], lines["canal"]),
    ])
    return len(both.drop_duplicates())


def build_checks(conn, frames: dict) -> list[dict]:
    """Every comparison between curated and the warehouse."""
    checks = []

    # dimensions: one row per distinct natural key (the unknown member is not counted)
    start, end = model.date_range(frames)
    expected_dims = {
        "dim_tiempo": (end - start).days + 1,
        "dim_producto": frames["productos"]["id"].nunique(),
        "dim_vendedor": frames["vendedores"]["id"].nunique(),
        "dim_canal": len(model.build_dim_canal(frames["pedidos"]["canal"], frames["clickstream"]["canal"])),
        "dim_mensajeria": frames["mensajerias"]["mensajeria_id"].nunique(),
    }
    for table, expected in expected_dims.items():
        where = "" if table == "dim_tiempo" else f"WHERE {db.surrogate_key(table)} <> -1"
        checks.append(_check(f"{table}.rows", int(expected), _scalar(conn, f"SELECT count(*) FROM dw.{table} {where}")))

    # fact_actividad_producto
    lines = frames["detalle_pedido"]
    known = set(frames["productos"]["id"].astype(int))
    product_of_line = lines["producto_id"].astype(int).where(lines["producto_id"].astype(int).isin(known), -1)
    expected_pairs = len(pd.DataFrame({"p": lines["pedido_id"].to_numpy(), "q": product_of_line.to_numpy()}).drop_duplicates())
    actividad = "dw.fact_actividad_producto"
    checks += [
        _check("fact_actividad_producto.rows", _expected_activity_rows(frames), _scalar(conn, f"SELECT count(*) FROM {actividad}")),
        _check("fact_actividad_producto.sum_monto", round(float(lines["subtotal"].sum()), 2),
               _scalar(conn, f"SELECT sum(monto) FROM {actividad}"), TOLERANCE),
        _check("fact_actividad_producto.sum_unidades", int(lines["cantidad"].sum()), _scalar(conn, f"SELECT sum(unidades) FROM {actividad}")),
        _check("fact_actividad_producto.sum_pedidos", expected_pairs, _scalar(conn, f"SELECT sum(pedidos) FROM {actividad}")),
    ]
    events = frames["clickstream"]["tipo"].value_counts()
    for tipo, column in model.EVENT_MEASURES.items():
        checks.append(_check(f"fact_actividad_producto.sum_{column} ({tipo})", int(events.get(tipo, 0)),
                             _scalar(conn, f"SELECT sum({column}) FROM {actividad}")))
    checks.append(_check("fact_actividad_producto.events_total", len(frames["clickstream"]),
                         _scalar(conn, f"SELECT sum(visitas + agregados_carrito + checkouts + compras_click) FROM {actividad}")))

    # fact_despachos
    envios = frames["envios"].merge(
        frames["pedidos"][["id", "fecha_pedido"]].rename(columns={"id": "pedido_id"}), on="pedido_id")
    hours = (pd.to_datetime(envios["fecha_despacho"]) - pd.to_datetime(envios["fecha_pedido"])).dt.total_seconds() / 3600
    delivery = (pd.to_datetime(envios["fecha_entrega"]) - pd.to_datetime(envios["fecha_despacho"])).dt.total_seconds() / 3600
    despachos = "dw.fact_despachos"
    checks += [
        _check("fact_despachos.count", int(frames["envios"]["pedido_id"].nunique()), _scalar(conn, f"SELECT count(*) FROM {despachos}")),
        _check("fact_despachos.sum_despachos", int(frames["envios"]["pedido_id"].nunique()), _scalar(conn, f"SELECT sum(despachos) FROM {despachos}")),
        _check("fact_despachos.sum_entregas", int(frames["envios"]["fecha_entrega"].notna().sum()), _scalar(conn, f"SELECT sum(entregas) FROM {despachos}")),
        _check("fact_despachos.sum_horas_despacho", round(float(hours.round(2).sum()), 2), _scalar(conn, f"SELECT sum(horas_despacho) FROM {despachos}"), TOLERANCE),
        _check("fact_despachos.sum_horas_entrega", round(float(delivery.round(2).sum()), 2), _scalar(conn, f"SELECT sum(horas_entrega) FROM {despachos}"), TOLERANCE),
    ]

    # information only: references that fell on the unknown member
    checks += [
        _check("fact_actividad_producto.rows_unknown_producto", 0,
               _scalar(conn, f"SELECT count(*) FROM {actividad} WHERE producto_sk = -1"), info=True),
        _check("fact_despachos.rows_unknown_mensajeria", 0,
               _scalar(conn, f"SELECT count(*) FROM {despachos} WHERE mensajeria_sk = -1"), info=True),
    ]
    return checks


def format_report(result: dict) -> str:
    lines = [f"Validación del data warehouse contra curated ({_ddmmyyyy(result['run_date'])})", ""]
    width = max(len(c["name"]) for c in result["checks"])
    for c in result["checks"]:
        status = "INFO" if c["info"] and c["actual"] != c["expected"] else ("OK" if c["ok"] else "FALLA")
        lines.append(f"  {status:<5} {c['name']:<{width}}  esperado={c['expected']}  obtenido={c['actual']}")
    failed = [c for c in result["checks"] if not c["ok"]]
    lines += ["", "RESULTADO: " + ("válido" if result["ok"] else f"{len(failed)} comprobaciones fallaron")]
    return "\n".join(lines)


def _ddmmyyyy(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")


def validate(conn=None, s3=None, frames=None, write_report: bool = True, run_date: str | None = None) -> dict:
    """Compare the warehouse with the curated zone. Returns
    {run_date, run_timestamp, ok, checks}; writes the same JSON to
    s3://datalake/reports/dw/fecha=<run date>/validation.json unless `write_report` is False."""
    from quality import lake

    client = s3 or lake.make_client()
    frames = frames if frames is not None else source.read_curated_frames(client)
    own = conn is None
    connection = db.connect() if own else conn
    try:
        checks = build_checks(connection, frames)
        connection.rollback()
    finally:
        if own:
            connection.close()
    now = datetime.now(timezone.utc)
    result = {
        "run_date": run_date or now.strftime("%Y-%m-%d"),
        "run_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ok": all(c["ok"] for c in checks),
        "checks": checks,
    }
    if write_report:
        client.put_object(Bucket=lake.BUCKET, Key=report_key(result["run_date"]),
                          Body=json.dumps(result, indent=2, ensure_ascii=False).encode("utf-8"),
                          ContentType="application/json")
    return result
