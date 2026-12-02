"""PostgreSQL vs MongoDB on the same logical data.

PostgreSQL stores the normalized model (`pedidos`, `detalle_pedido`, `productos` with a JSONB `attrs`
column and a GIN index). MongoDB stores the idiomatic document model: an order with its lines
embedded (the category is copied into each line) and a product document with a native `attrs`
sub-document and a wildcard index. Both engines answer the same questions and the harness checks
that the answers are equal before it reports a time.
"""
from __future__ import annotations

import json
import random

import psycopg2
import psycopg2.extras
from pymongo import MongoClient, WriteConcern
from pymongo.collection import Collection

from bench import cleanup, datagen, names, stats
from bench.config import BenchConfig, Endpoints
from bench.workloads.common import close_enough, make_record, operation_samples

BATCH = 1000

PG_SCHEMA = """
create table productos (id int primary key, categoria text not null, nombre text not null,
                        precio numeric(10,2) not null, attrs jsonb not null);
create index productos_categoria on productos (categoria);
create index productos_attrs_gin on productos using gin (attrs jsonb_path_ops);
create table pedidos (id int primary key, comprador_id int not null, vendedor_id int not null,
                      estado text not null, fecha timestamp not null, monto numeric(12,2) not null);
create table detalle_pedido (pedido_id int not null, linea int not null, producto_id int not null,
                             cantidad int not null, precio_unitario numeric(10,2) not null,
                             primary key (pedido_id, linea));
"""

PG_ORDER_WITH_LINES = """
select p.id, p.comprador_id, p.vendedor_id, p.estado, p.fecha, p.monto,
       d.linea, d.producto_id, d.cantidad, d.precio_unitario
from pedidos p join detalle_pedido d on d.pedido_id = p.id where p.id = %s
"""

PG_AGGREGATE = """
select pr.categoria, to_char(p.fecha, 'YYYY-MM') as mes, sum(d.cantidad * d.precio_unitario) as total
from pedidos p
join detalle_pedido d on d.pedido_id = p.id
join productos pr on pr.id = d.producto_id
group by pr.categoria, to_char(p.fecha, 'YYYY-MM')
"""

MONGO_AGGREGATE = [
    {"$unwind": "$lines"},
    {"$group": {"_id": {"categoria": "$lines.categoria", "mes": {"$dateToString": {"format": "%Y-%m", "date": "$fecha"}}},
                "total": {"$sum": {"$multiply": ["$lines.cantidad", "$lines.precio_unitario"]}}}},
]

WRITE_CONCERN = WriteConcern(w=1, j=True)  # acknowledged after the journal flush, like a PostgreSQL commit


# --- loading ---

def _chunks(items: list, size: int = BATCH):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def pg_load_products(cur, products: list[dict]) -> None:
    rows = [(p["id"], p["categoria"], p["nombre"], p["precio"], json.dumps(p["attrs"])) for p in products]
    psycopg2.extras.execute_values(cur, "insert into productos values %s", rows, page_size=BATCH)


def pg_load_orders(cur, orders: list[dict]) -> None:
    for chunk in _chunks(orders):
        psycopg2.extras.execute_values(
            cur, "insert into pedidos values %s",
            [(o["id"], o["comprador_id"], o["vendedor_id"], o["estado"], o["fecha"], o["monto"]) for o in chunk],
            page_size=BATCH)
        psycopg2.extras.execute_values(
            cur, "insert into detalle_pedido values %s",
            [(o["id"], n, l["producto_id"], l["cantidad"], l["precio_unitario"])
             for o in chunk for n, l in enumerate(o["lines"], start=1)], page_size=BATCH)


def mongo_order_document(order: dict) -> dict:
    return {"_id": order["id"], "comprador_id": order["comprador_id"], "vendedor_id": order["vendedor_id"],
            "estado": order["estado"], "fecha": order["fecha"], "monto": order["monto"], "lines": order["lines"]}


def mongo_load_orders(collection: Collection, orders: list[dict]) -> None:
    for chunk in _chunks(orders):
        collection.insert_many([mongo_order_document(o) for o in chunk], ordered=False)


def mongo_load_products(collection: Collection, products: list[dict]) -> None:
    for chunk in _chunks(products):
        collection.insert_many([{"_id": p["id"], "categoria": p["categoria"], "nombre": p["nombre"],
                                 "precio": p["precio"], "attrs": p["attrs"]} for p in chunk], ordered=False)


# --- the workloads ---

def run(cfg: BenchConfig, endpoints: Endpoints, dataset: datagen.Dataset) -> list[dict]:
    conn = cleanup.pg_connect(endpoints, names.PG_DATABASE)
    mongo = MongoClient(endpoints.mongo_uri, serverSelectionTimeoutMS=10000)
    try:
        db = mongo.get_database(names.MONGO_DATABASE, write_concern=WRITE_CONCERN)
        return _run(cfg, dataset, conn, db)
    finally:
        conn.close()
        mongo.close()


def _run(cfg: BenchConfig, dataset: datagen.Dataset, conn, db) -> list[dict]:
    orders = dataset.orders
    records = []
    rng = random.Random(f"{cfg.seed}:bench:pg_mongo")

    with conn.cursor() as cur:
        cur.execute(PG_SCHEMA)
        pg_load_products(cur, dataset.products)
    conn.commit()
    mongo_load_products(db.productos, dataset.products)
    db.productos.create_index("categoria")
    db.productos.create_index([("attrs.$**", 1)])
    items = len(orders)

    # 1. bulk insert: every run starts from empty order tables / collection (untimed) and ends loaded.
    def pg_prepare():
        with conn.cursor() as cur:
            cur.execute("truncate pedidos, detalle_pedido")
        conn.commit()

    def pg_insert():
        with conn.cursor() as cur:
            pg_load_orders(cur, orders)
        conn.commit()

    pg_ms = stats.timed_repetitions(pg_insert, cfg.repetitions, cfg.warmup, prepare=pg_prepare)
    mongo_ms = stats.timed_repetitions(lambda: mongo_load_orders(db.pedidos, orders), cfg.repetitions, cfg.warmup,
                                       prepare=db.pedidos.drop)
    base = {"items": items, "lines": sum(len(o["lines"]) for o in orders), "batch": BATCH}
    records.append(make_record("bulk_insert_orders", "postgresql", pg_ms, unit="ms", better="lower", sample_kind="run",
                               warmup=cfg.warmup, params={**base, "method": "execute_values, one transaction"}))
    records.append(make_record("bulk_insert_orders", "mongodb", mongo_ms, unit="ms", better="lower", sample_kind="run",
                               warmup=cfg.warmup, params={**base, "method": "insert_many unordered", "write_concern": "w=1,j=true"}))

    # 2. point lookup: an order with its lines by key (PostgreSQL joins two tables, MongoDB reads one document).
    ids = [o["id"] for o in orders]

    def draw_ids(r):
        return [r.choice(ids) for _ in range(cfg.lookups)]

    def pg_lookup(order_id):
        with conn.cursor() as cur:
            cur.execute(PG_ORDER_WITH_LINES, (order_id,))
            if not cur.fetchall():
                raise AssertionError(f"order {order_id} not found")

    def mongo_lookup(order_id):
        if db.pedidos.find_one({"_id": order_id}) is None:
            raise AssertionError(f"order {order_id} not found")

    conn.autocommit = True
    for engine, operation in (("postgresql", pg_lookup), ("mongodb", mongo_lookup)):
        samples = operation_samples(operation, draw_ids, cfg.repetitions, cfg.warmup, random.Random(rng.random()))
        records.append(make_record("point_lookup", engine, samples, unit="ms", better="lower", sample_kind="operation",
                                   warmup=cfg.warmup, params={"per_repetition": cfg.lookups, "returns": "order with its lines"}))

    # 3. aggregation: amount per category and month (verified against the ground truth).
    expected = datagen.expected_aggregate(dataset)

    def pg_aggregate():
        with conn.cursor() as cur:
            cur.execute(PG_AGGREGATE)
            return {(c, m): float(t) for c, m, t in cur.fetchall()}

    def mongo_aggregate():
        return {(d["_id"]["categoria"], d["_id"]["mes"]): d["total"] for d in db.pedidos.aggregate(MONGO_AGGREGATE)}

    for engine, aggregate in (("postgresql", pg_aggregate), ("mongodb", mongo_aggregate)):
        result = aggregate()
        _assert_same_groups(engine, result, expected)
        durations = stats.timed_repetitions(aggregate, cfg.repetitions, cfg.warmup)
        records.append(make_record("aggregation_category_month", engine, durations, unit="ms", better="lower",
                                   sample_kind="run", warmup=cfg.warmup,
                                   params={"orders": items, "result_rows": len(result),
                                           "model": "join of 3 tables" if engine == "postgresql" else "unwind of embedded lines"}))

    # 4. catalog query on variable attributes: category + two attribute equalities.
    categoria, filters = datagen.pick_catalog_query(dataset)
    expected_matches = datagen.expected_catalog_matches(dataset, categoria, filters)

    def pg_catalog(_):
        with conn.cursor() as cur:
            cur.execute("select id from productos where categoria = %s and attrs @> %s::jsonb",
                        (categoria, json.dumps(filters)))
            return len(cur.fetchall())

    mongo_filter = {"categoria": categoria, **{f"attrs.{k}": v for k, v in filters.items()}}

    def mongo_catalog(_):
        return len(list(db.productos.find(mongo_filter, {"_id": 1})))

    with conn.cursor() as cur:
        cur.execute("explain select id from productos where categoria = %s and attrs @> %s::jsonb",
                    (categoria, json.dumps(filters)))
        pg_plan = " ".join(row[0] for row in cur.fetchall())
    mongo_plan = json.dumps(db.productos.find(mongo_filter, {"_id": 1}).explain()["queryPlanner"]["winningPlan"])
    plans = {"postgresql": ("Index" in pg_plan, pg_catalog), "mongodb": ("IXSCAN" in mongo_plan, mongo_catalog)}
    for engine, (uses_index, operation) in plans.items():
        found = operation(None)
        if found != expected_matches:
            raise AssertionError(f"{engine} catalog query returned {found} products, expected {expected_matches}")
        samples = operation_samples(operation, lambda r: [None] * cfg.lookups, cfg.repetitions, cfg.warmup, rng)
        records.append(make_record("catalog_attr_query", engine, samples, unit="ms", better="lower",
                                   sample_kind="operation", warmup=cfg.warmup,
                                   params={"per_repetition": cfg.lookups, "products": len(dataset.products),
                                           "result_rows": found, "uses_index": uses_index,
                                           "query": f"{categoria} {json.dumps(filters, sort_keys=True)}",
                                           "index": "GIN jsonb_path_ops + btree(categoria)" if engine == "postgresql"
                                           else "wildcard attrs.$** + categoria"}))

    # 5. update of a single record by key.
    states = datagen.STATES

    def draw_updates(r):
        return [(r.choice(ids), r.choice(states)) for _ in range(cfg.updates)]

    def pg_update(arg):
        with conn.cursor() as cur:
            cur.execute("update pedidos set estado = %s where id = %s", (arg[1], arg[0]))
            if cur.rowcount != 1:
                raise AssertionError("update did not match one row")

    def mongo_update(arg):
        if db.pedidos.update_one({"_id": arg[0]}, {"$set": {"estado": arg[1]}}).matched_count != 1:
            raise AssertionError("update did not match one document")

    for engine, operation in (("postgresql", pg_update), ("mongodb", mongo_update)):
        samples = operation_samples(operation, draw_updates, cfg.repetitions, cfg.warmup, random.Random(rng.random()))
        write = "autocommit, synchronous_commit on" if engine == "postgresql" else "w=1,j=true"
        records.append(make_record("update_single", engine, samples, unit="ms", better="lower", sample_kind="operation",
                                   warmup=cfg.warmup, params={"per_repetition": cfg.updates, "durability": write}))
    return records


def _assert_same_groups(engine: str, got: dict, expected: dict) -> None:
    if set(got) != set(expected):
        raise AssertionError(f"{engine} aggregation returned different groups than the dataset")
    wrong = [key for key, total in expected.items() if not close_enough(got[key], total, 0.05)]
    if wrong:
        raise AssertionError(f"{engine} aggregation differs from the dataset in {len(wrong)} groups, e.g. {wrong[0]}")
