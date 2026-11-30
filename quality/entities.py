"""Catalogue of the entities the quality stage processes.

One `Entity` per raw object family (`raw/<source>/<name>/...`): where it comes
from, its business key, how its versions are ordered, how its columns are typed
and how the curated zone is partitioned. The dict is ordered so that parents
are processed before the children that reference them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Entity:
    name: str
    source: str  # postgres | mongo | csv | kafka
    key: tuple  # business key; also the sort order of the curated files
    version: str | None = None  # column that orders versions of the same key (None: later raw object wins)
    timestamps: tuple = ()
    integers: tuple = ()
    numbers: tuple = ()
    json_columns: tuple = ()  # nested documents stored as JSON text
    required: tuple = ()  # columns that must be present and parseable (R10)
    partition_col: str | None = None  # business date column used as `fecha=` partition
    # (entity, foreign key here, date column there): children inherit the parent's date.
    partition_via: tuple | None = None

    @property
    def partitioned(self) -> bool:
        return self.partition_col is not None or self.partition_via is not None


def _entities() -> dict[str, Entity]:
    audit = ("created_at", "updated_at")
    specs = [
        Entity("categorias", "postgres", ("id",), "updated_at", audit, ("id",)),
        Entity("vendedores", "postgres", ("id",), "updated_at", audit, ("id",)),
        Entity("compradores", "postgres", ("id",), "updated_at", audit, ("id",)),
        Entity("productos", "postgres", ("id",), "updated_at", audit, ("id", "vendedor_id", "categoria_id"), ("precio",)),
        Entity(
            "pedidos", "postgres", ("id",), "updated_at", audit + ("fecha_pedido",),
            ("id", "comprador_id", "vendedor_id"), ("monto",),
            required=("comprador_id", "vendedor_id", "canal", "monto", "fecha_pedido"),
            partition_col="fecha_pedido",
        ),
        Entity(
            "detalle_pedido", "postgres", ("id",), "updated_at", audit,
            ("id", "pedido_id", "producto_id", "cantidad"), ("precio_unitario", "subtotal"),
            partition_via=("pedidos", "pedido_id", "fecha_pedido"),
        ),
        Entity(
            "pagos", "postgres", ("id",), "updated_at", audit + ("fecha_pago",), ("id", "pedido_id"), ("monto",),
            partition_via=("pedidos", "pedido_id", "fecha_pedido"),
        ),
        Entity(
            "catalogo", "mongo", ("producto_id",), "actualizado_en", ("actualizado_en",), ("_id", "producto_id"),
            json_columns=("atributos",),
        ),
        Entity(
            "resenas", "mongo", ("_id",), None, ("fecha",), ("_id", "producto_id", "comprador_id", "puntaje"),
            required=("producto_id", "puntaje", "fecha"), partition_col="fecha",
        ),
        Entity("mensajerias", "csv", ("mensajeria_id",), None, (), ("mensajeria_id",)),
        Entity(
            "envios", "csv", ("pedido_id",), None, ("fecha_despacho", "fecha_entrega"), ("pedido_id", "mensajeria_id"),
            required=("pedido_id", "fecha_despacho"), partition_col="fecha_despacho",
        ),
        Entity(
            "clickstream", "kafka", ("event_id",), None, ("ts",), ("comprador_id", "producto_id"),
            required=("event_id", "producto_id", "tipo", "canal", "ts"), partition_col="ts",
        ),
    ]
    return {spec.name: spec for spec in specs}


ENTITIES: dict[str, Entity] = _entities()


def normalize_types(df: pd.DataFrame, spec: Entity) -> pd.DataFrame:
    """Typed copy of a raw frame. Values that cannot be parsed become NA/NaT and
    are caught by the required-field rule (R10) instead of aborting the run."""
    df = df.copy()
    for column in spec.timestamps:
        if column in df:
            parsed = pd.to_datetime(df[column], format="ISO8601", utc=True, errors="coerce")
            df[column] = parsed.dt.tz_convert(None)
    for column in spec.integers:
        if column in df:
            df[column] = pd.to_numeric(df[column], errors="coerce").astype("Int64")
    for column in spec.numbers:
        if column in df:
            df[column] = pd.to_numeric(df[column], errors="coerce").astype("float64")
    for column in spec.json_columns:
        if column in df:
            df[column] = df[column].map(
                lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False) if isinstance(v, (dict, list)) else v
            )
    return df
