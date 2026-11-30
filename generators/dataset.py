"""Assembles every generated dataset (PostgreSQL, MongoDB and CSV sources)."""
from __future__ import annotations

from config import Config
from documents import generate_catalogo, generate_resenas
from relational import generate_relational
from shipments import generate_envios, generate_mensajerias


def build_all(cfg: Config) -> dict[str, list[dict]]:
    data = generate_relational(cfg)
    data["catalogo"] = generate_catalogo(cfg, data["categorias"], data["productos"])
    data["resenas"] = generate_resenas(cfg, data["productos"], data["pedidos"], data["detalle_pedido"])
    data["mensajerias"] = generate_mensajerias(cfg)
    data["envios"] = generate_envios(cfg, data["pedidos"])
    return data
