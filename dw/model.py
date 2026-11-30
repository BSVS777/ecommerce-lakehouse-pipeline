"""Pure transformations curated -> star schema (pandas only, no I/O).

Dimensions are built from the curated reference data; facts are aggregated to
their grain from the curated events, with natural keys replaced by the
surrogate keys of the dimensions (`keys`, see `dw.db.load_key_maps`).
Grain, measures and the reasoning behind them: docs/dw-model.md.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

UNKNOWN_SK = -1  # surrogate key of the "unknown member" of every dimension

DIM_COLUMNS = {
    "dim_tiempo": ["fecha", "dia", "mes", "nombre_mes", "anio_mes", "trimestre", "anio",
                   "semana_iso", "dia_semana", "nombre_dia", "es_fin_de_semana"],
    "dim_producto": ["producto_id", "nombre", "categoria", "precio_lista", "activo"],
    "dim_vendedor": ["vendedor_id", "nombre", "provincia"],
    "dim_canal": ["canal", "descripcion"],
    "dim_mensajeria": ["mensajeria_id", "nombre", "cobertura"],
}

ACTIVIDAD_GRAIN = ["tiempo_sk", "producto_sk", "vendedor_sk", "canal_sk"]
FACT_COLUMNS = {
    "fact_actividad_producto": ACTIVIDAD_GRAIN + [
        "visitas", "agregados_carrito", "checkouts", "compras_click", "pedidos", "unidades", "monto"],
    "fact_despachos": ["pedido_id", "tiempo_sk", "vendedor_sk", "canal_sk", "mensajeria_sk",
                       "despachos", "entregas", "horas_despacho", "horas_entrega"],
}

# clickstream `tipo` -> measure of fact_actividad_producto
EVENT_MEASURES = {
    "view": "visitas",
    "add_to_cart": "agregados_carrito",
    "checkout": "checkouts",
    "purchase": "compras_click",
}

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]
DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
CANALES = {"web": "Sitio web", "app": "Aplicación móvil"}

# curated entity -> its date columns (the calendar must cover all of them)
DATE_COLUMNS = {
    "pedidos": ("fecha_pedido",),
    "clickstream": ("ts",),
    "envios": ("fecha_despacho", "fecha_entrega"),
}


# --- dimensions ---------------------------------------------------------------------

def build_dim_tiempo(start: date, end: date) -> pd.DataFrame:
    """One row per calendar day from `start` to `end`, both included."""
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    days = pd.date_range(start, end, freq="D")
    weekday = days.weekday  # 0 = Monday
    return pd.DataFrame({
        "fecha": days.date,
        "dia": days.day,
        "mes": days.month,
        "nombre_mes": [MESES[m - 1] for m in days.month],
        "anio_mes": days.strftime("%Y-%m"),
        "trimestre": days.quarter,
        "anio": days.year,
        "semana_iso": days.isocalendar().week.to_numpy(dtype="int64"),
        "dia_semana": weekday + 1,
        "nombre_dia": [DIAS[d] for d in weekday],
        "es_fin_de_semana": weekday >= 5,
    })[DIM_COLUMNS["dim_tiempo"]]


def date_range(frames: dict[str, pd.DataFrame]) -> tuple[date, date]:
    """First and last calendar day found in the date columns of the curated frames."""
    values = []
    for entity, columns in DATE_COLUMNS.items():
        for column in columns:
            if entity in frames and column in frames[entity]:
                series = pd.to_datetime(frames[entity][column]).dropna()
                if len(series):
                    values += [series.min(), series.max()]
    if not values:
        raise ValueError("no dates found in the curated frames: nothing to build a calendar from")
    return min(values).date(), max(values).date()


def build_dim_producto(productos: pd.DataFrame, categorias: pd.DataFrame) -> pd.DataFrame:
    names = categorias[["id", "nombre"]].rename(columns={"id": "categoria_id", "nombre": "categoria"})
    merged = productos.merge(names, on="categoria_id", how="left")
    merged["categoria"] = merged["categoria"].fillna("Desconocida")
    merged = merged.rename(columns={"id": "producto_id", "precio": "precio_lista"})
    return merged[DIM_COLUMNS["dim_producto"]].sort_values("producto_id").reset_index(drop=True)


def build_dim_vendedor(vendedores: pd.DataFrame) -> pd.DataFrame:
    """Only the business attributes: contact data (`correo`) is deliberately left out."""
    out = vendedores.rename(columns={"id": "vendedor_id"})
    return out[DIM_COLUMNS["dim_vendedor"]].sort_values("vendedor_id").reset_index(drop=True)


def build_dim_canal(*channel_series: pd.Series) -> pd.DataFrame:
    """web and app always; any other value found in the data is added so facts can reference it."""
    seen = set(CANALES)
    for series in channel_series:
        seen |= set(series.dropna().astype(str))
    return pd.DataFrame(
        [{"canal": c, "descripcion": CANALES.get(c, f"Canal {c}")} for c in sorted(seen)]
    )[DIM_COLUMNS["dim_canal"]]


def build_dim_mensajeria(mensajerias: pd.DataFrame) -> pd.DataFrame:
    return mensajerias[DIM_COLUMNS["dim_mensajeria"]].sort_values("mensajeria_id").reset_index(drop=True)


# --- facts --------------------------------------------------------------------------

def _sk(values: pd.Series, mapping: dict) -> pd.Series:
    """Surrogate keys for natural keys; anything missing from the dimension is the unknown member."""
    return values.astype(object).map(mapping).fillna(UNKNOWN_SK).astype("int64")


def _tiempo_sk(dates: pd.Series, mapping: dict) -> pd.Series:
    """Dates must exist in dim_tiempo (it is generated from the same data): a missing one is a bug."""
    keys = dates.map(mapping)
    if keys.isna().any():
        missing = dates[keys.isna()].iloc[0]
        raise LookupError(f"dim_tiempo has no row for {missing.isoformat()}: reload the dimensions first")
    return keys.astype("int64")


def _activity_keys(fechas: pd.Series, producto_id: pd.Series, canal: pd.Series,
                   producto_vendedor: dict, keys: dict) -> pd.DataFrame:
    """Surrogate keys of the grain. The seller is the one of the product (docs/decisions.md D-24)."""
    return pd.DataFrame({
        "tiempo_sk": _tiempo_sk(fechas, keys["tiempo"]).to_numpy(),
        "producto_sk": _sk(producto_id, keys["producto"]).to_numpy(),
        "vendedor_sk": _sk(producto_id.astype(object).map(producto_vendedor), keys["vendedor"]).to_numpy(),
        "canal_sk": _sk(canal, keys["canal"]).to_numpy(),
    })


def build_fact_actividad(clickstream: pd.DataFrame, detalle_pedido: pd.DataFrame, pedidos: pd.DataFrame,
                         productos: pd.DataFrame, keys: dict) -> pd.DataFrame:
    """Day x product x seller x channel: funnel counts from the clickstream plus sales from the order lines.

    Keys are mapped BEFORE aggregating, so several unknown products collapse into the
    unknown member without counting an order twice."""
    measures = FACT_COLUMNS["fact_actividad_producto"][len(ACTIVIDAD_GRAIN):]
    producto_vendedor = dict(zip(productos["id"].astype(object), productos["vendedor_id"].astype(object)))

    unexpected = set(clickstream["tipo"].dropna().unique()) - set(EVENT_MEASURES)
    if unexpected:
        raise ValueError(f"unexpected clickstream event types {sorted(unexpected)}: add them to EVENT_MEASURES")
    if len(clickstream):
        clicks = _activity_keys(pd.to_datetime(clickstream["ts"]).dt.date.reset_index(drop=True),
                                clickstream["producto_id"].reset_index(drop=True),
                                clickstream["canal"].reset_index(drop=True), producto_vendedor, keys)
        clicks["medida"] = clickstream["tipo"].map(EVENT_MEASURES).to_numpy()
        funnel = (clicks.groupby(ACTIVIDAD_GRAIN + ["medida"]).size().unstack("medida", fill_value=0)
                  .reindex(columns=list(EVENT_MEASURES.values()), fill_value=0).reset_index())
    else:
        funnel = pd.DataFrame(columns=ACTIVIDAD_GRAIN + list(EVENT_MEASURES.values()))

    order_dates = pedidos[["id", "canal", "fecha_pedido"]].rename(columns={"id": "pedido_id"})
    lines = detalle_pedido.merge(order_dates, on="pedido_id", how="inner")
    if len(lines):
        sales = _activity_keys(pd.to_datetime(lines["fecha_pedido"]).dt.date.reset_index(drop=True),
                               lines["producto_id"].reset_index(drop=True),
                               lines["canal"].reset_index(drop=True), producto_vendedor, keys)
        sales["pedido_id"] = lines["pedido_id"].to_numpy()
        sales["unidades"] = lines["cantidad"].to_numpy()
        sales["monto"] = lines["subtotal"].astype("float64").to_numpy()
        sales = (sales.groupby(ACTIVIDAD_GRAIN)
                 .agg(pedidos=("pedido_id", "nunique"), unidades=("unidades", "sum"), monto=("monto", "sum"))
                 .reset_index())
    else:
        sales = pd.DataFrame(columns=ACTIVIDAD_GRAIN + ["pedidos", "unidades", "monto"])

    fact = funnel.merge(sales, on=ACTIVIDAD_GRAIN, how="outer")
    fact = fact.rename(columns=EVENT_MEASURES)
    for column in measures:
        fact[column] = fact[column].fillna(0)
    fact["monto"] = fact["monto"].astype("float64").round(2)
    for column in ACTIVIDAD_GRAIN + [m for m in measures if m != "monto"]:
        fact[column] = fact[column].astype("int64")
    return fact[FACT_COLUMNS["fact_actividad_producto"]].sort_values(ACTIVIDAD_GRAIN).reset_index(drop=True)


def build_fact_despachos(envios: pd.DataFrame, pedidos: pd.DataFrame, keys: dict) -> pd.DataFrame:
    """One row per dispatched order. Shipments without a curated order are not loaded
    (quality rule R09 rejects them; validation would show the missing row anyway)."""
    orders = pedidos[["id", "vendedor_id", "canal", "fecha_pedido"]].rename(columns={"id": "pedido_id"})
    merged = envios.merge(orders, on="pedido_id", how="inner")
    despacho = pd.to_datetime(merged["fecha_despacho"])
    entrega = pd.to_datetime(merged["fecha_entrega"])
    horas_despacho = ((despacho - pd.to_datetime(merged["fecha_pedido"])).dt.total_seconds() / 3600).round(2)
    horas_entrega = ((entrega - despacho).dt.total_seconds() / 3600).round(2)
    fact = pd.DataFrame({
        "pedido_id": merged["pedido_id"].astype("int64").to_numpy(),
        "tiempo_sk": _tiempo_sk(despacho.dt.date.reset_index(drop=True), keys["tiempo"]).to_numpy(),
        "vendedor_sk": _sk(merged["vendedor_id"].reset_index(drop=True), keys["vendedor"]).to_numpy(),
        "canal_sk": _sk(merged["canal"].reset_index(drop=True), keys["canal"]).to_numpy(),
        "mensajeria_sk": _sk(merged["mensajeria_id"].reset_index(drop=True), keys["mensajeria"]).to_numpy(),
        "despachos": 1,
        "entregas": entrega.notna().astype("int64").to_numpy(),
        "horas_despacho": horas_despacho.to_numpy(),
        "horas_entrega": horas_entrega.to_numpy(),
    })
    return fact[FACT_COLUMNS["fact_despachos"]].sort_values("pedido_id").reset_index(drop=True)
