"""Shipment records exported as CSV (courier system); driven by each order's shipment plan."""
from __future__ import annotations

from config import Config, rng_for
from dirty import invert_entrega
from relational import MENSAJERIAS


def generate_mensajerias(cfg: Config) -> list[dict]:
    return [
        {"mensajeria_id": m["id"], "nombre": m["nombre"], "cobertura": m["cobertura"]} for m in MENSAJERIAS
    ]


def generate_envios(cfg: Config, pedidos: list[dict]) -> list[dict]:
    """One row per dispatched order; delivery is empty while the parcel is in transit."""
    envios = []
    for pedido in pedidos:
        if pedido["estado"] not in ("enviado", "entregado"):
            continue
        envios.append(
            {
                "pedido_id": pedido["id"],
                "mensajeria_id": pedido["_mensajeria_id"],
                "fecha_despacho": pedido["_despacho"],
                "fecha_entrega": pedido["_entrega"],
                "estado": "entregado" if pedido["estado"] == "entregado" else "en_transito",
            }
        )
    invert_entrega(envios, rng_for(cfg, "dirty:envio_fechas"), cfg.dirty_envio_fechas_invertidas)
    return envios
