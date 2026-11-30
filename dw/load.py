"""Warehouse loads. Dimensions are upserted (surrogate keys stay stable); facts are
rebuilt completely inside one transaction (docs/decisions.md D-23)."""
from __future__ import annotations

from . import db, model, source


def _frames(frames, s3):
    return frames if frames is not None else source.read_curated_frames(s3)


def dimension_frames(frames: dict) -> dict:
    """dimension table -> DataFrame built from the curated frames."""
    start, end = model.date_range(frames)
    return {
        "dim_tiempo": model.build_dim_tiempo(start, end),
        "dim_producto": model.build_dim_producto(frames["productos"], frames["categorias"]),
        "dim_vendedor": model.build_dim_vendedor(frames["vendedores"]),
        "dim_canal": model.build_dim_canal(frames["pedidos"]["canal"], frames["clickstream"]["canal"]),
        "dim_mensajeria": model.build_dim_mensajeria(frames["mensajerias"]),
    }


def load_dimensions(conn=None, s3=None, frames=None) -> dict:
    """Create the schema if needed and upsert every dimension from curated.
    Returns {table: {rows, inserted, updated, unchanged}}."""
    frames = _frames(frames, s3)
    dims = dimension_frames(frames)
    result = {}
    with db.transaction(conn) as connection:
        db.run_ddl(connection)
        for table in db.DIMENSIONS:
            result[table] = db.upsert_dimension(connection, table, dims[table])
    return result
