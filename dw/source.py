"""Reads the curated zone (Parquet in MinIO) with the helpers of the quality package."""
from __future__ import annotations

import pandas as pd

# every curated entity the warehouse is built from
ENTITIES = ("categorias", "vendedores", "productos", "mensajerias",
            "pedidos", "detalle_pedido", "envios", "clickstream")


def read_curated_frames(s3=None) -> dict[str, pd.DataFrame]:
    """All curated entities the warehouse needs. Raises LookupError, with the name of the
    entity, when the quality stage has not produced one of them."""
    from quality import lake  # mounted at /app/quality (and /opt/airflow/quality)

    client = s3 or lake.make_client()
    return {entity: lake.read_curated(client, entity) for entity in ENTITIES}
