"""Pure generators for the MongoDB side: product catalog and customer reviews."""
from __future__ import annotations

from datetime import datetime, time, timedelta

from catalog_data import CATEGORIAS
from config import Config, rng_for
from dirty import corrupt_puntaje, orphan_producto

TEXTOS = {
    1: ["No llego como se describe.", "Muy mala calidad, no lo recomiendo.", "Tardo demasiado y vino danado."],
    2: ["Regular, esperaba algo mejor.", "Cumple a medias con la descripcion."],
    3: ["Normal, nada especial.", "Cumple su funcion, el empaque podria mejorar."],
    4: ["Buen producto, llego en buen estado.", "Buena relacion calidad precio."],
    5: ["Excelente, tal como se describe.", "Muy buena compra, lo recomiendo.", "Llego rapido y en perfecto estado."],
}


def generate_catalogo(cfg: Config, categorias: list[dict], productos: list[dict]) -> list[dict]:
    """One document per product; `atributos` differ by category (schemaless on purpose)."""
    rng = rng_for(cfg, "catalogo")
    category_name = {c["id"]: c["nombre"] for c in categorias}
    docs = []
    for producto in productos:
        spec = CATEGORIAS[producto["categoria_id"] - 1]
        categoria = category_name[producto["categoria_id"]]
        marca = producto["nombre"].split()[-1]
        docs.append(
            {
                "_id": producto["id"],
                "producto_id": producto["id"],
                "nombre": producto["nombre"],
                "categoria": categoria,
                "marca": marca,
                "descripcion": f"{producto['nombre']}. Categoria {categoria}.",
                "atributos": {name: rng.choice(options) for name, options in spec["atributos"].items()},
                "etiquetas": [categoria.lower(), marca.lower()],
                "actualizado_en": producto["updated_at"],
            }
        )
    return docs


def generate_resenas(
    cfg: Config, productos: list[dict], pedidos: list[dict], detalles: list[dict]
) -> list[dict]:
    """Reviews written by buyers about products from delivered orders."""
    rng = rng_for(cfg, "resenas")
    end = datetime.combine(cfg.reference_date, time.min)
    order = {o["id"]: o for o in pedidos}
    delivered = [d for d in detalles if order[d["pedido_id"]]["estado"] == "entregado"]
    chosen = sorted(rng.sample(range(len(delivered)), min(cfg.n_resenas, len(delivered))))
    resenas = []
    for new_id, index in enumerate(chosen, start=1):
        linea = delivered[index]
        pedido = order[linea["pedido_id"]]
        puntaje = rng.choices([1, 2, 3, 4, 5], weights=[4, 6, 12, 34, 44])[0]
        fecha = pedido["_entrega"] + timedelta(days=rng.uniform(1, 12))
        resenas.append(
            {
                "_id": new_id,
                "producto_id": linea["producto_id"],
                "comprador_id": pedido["comprador_id"],
                "puntaje": puntaje,
                "texto": rng.choice(TEXTOS[puntaje]),
                "fecha": min(fecha, end - timedelta(seconds=1)).replace(microsecond=0),
            }
        )
    corrupt_puntaje(resenas, rng_for(cfg, "dirty:puntaje"), cfg.dirty_resena_puntaje_invalido)
    orphan_producto(
        resenas,
        rng_for(cfg, "dirty:resena_producto"),
        cfg.dirty_resena_producto_inexistente,
        max(p["id"] for p in productos),
    )
    return resenas
