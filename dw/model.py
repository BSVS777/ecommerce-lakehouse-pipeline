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
