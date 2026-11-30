"""The whole stage against an in-memory lake: outputs, report and idempotency."""
import io
import json

import pandas as pd

from quality import run as quality_run

from .conftest import comprador, detalle, envio, evento, pago, pedido, resena

RUN_DATE = "2026-11-30"
TS0 = "2026-01-01T00:00:00.000"


def put_raw(s3, source, entity, rows, fecha="2026-11-30", n=1):
    body = "\n".join(json.dumps(r) for r in rows).encode()
    s3.store[f"raw/{source}/{entity}/fecha={fecha}/{entity}_2026113007000{n}_aaaaaaaa.json"] = body


def seed(s3):
    put_raw(s3, "postgres", "categorias", [{"id": 1, "nombre": "Ropa", "created_at": TS0, "updated_at": TS0}])
    put_raw(s3, "postgres", "productos", [{"id": 1, "vendedor_id": 1, "categoria_id": 1, "nombre": "p", "precio": 5.0,
                                          "activo": True, "created_at": TS0, "updated_at": TS0}])
    put_raw(s3, "postgres", "compradores", [comprador(1), comprador(2, correo="bad")])
    put_raw(s3, "postgres", "pedidos", [pedido(1), pedido(2, monto=0), pedido(3, canal="WEB ")], n=1)
    put_raw(s3, "postgres", "pedidos", [pedido(1, estado="cancelado", updated_at="2026-11-03T00:00:00.000")],
            fecha="2026-12-01", n=2)
    put_raw(s3, "postgres", "detalle_pedido", [detalle(1, pedido_id=1), detalle(2, pedido_id=2)])
    put_raw(s3, "postgres", "pagos", [pago(1, pedido_id=1), pago(2, pedido_id=2)])
    put_raw(s3, "mongo", "resenas", [resena(1), resena(2, puntaje=9), resena(3, producto_id=99)])
    put_raw(s3, "csv", "envios", [envio(1), envio(3, fecha_entrega="2026-11-01T00:00:00")])
    put_raw(s3, "kafka", "clickstream", [evento("a"), evento("a"), evento("b", canal=" APP")])


def read(s3, key):
    return pd.read_parquet(io.BytesIO(s3.store[key]))


def test_run_writes_partitioned_curated_rejected_with_reason_and_report(fake_s3):
    seed(fake_s3)
    report = quality_run.run(fake_s3, run_date=RUN_DATE)

    assert "curated/pedidos/fecha=2026-11-02/part-0000.parquet" in fake_s3.store
    assert "curated/categorias/part-0000.parquet" in fake_s3.store
    assert read(fake_s3, "curated/pedidos/fecha=2026-11-02/part-0000.parquet")["id"].tolist() == [1, 3]
    rejected = read(fake_s3, "rejected/pedidos/fecha=2026-11-30/part-0000.parquet")
    assert rejected["id"].tolist() == [2] and rejected["rule_id"].tolist() == ["R02"] and rejected["motivo"].iloc[0]
    assert read(fake_s3, "rejected/detalle_pedido/fecha=2026-11-30/part-0000.parquet")["rule_id"].tolist() == ["R09"]

    stored = json.loads(fake_s3.store["reports/quality/fecha=2026-11-30/quality_report.json"])
    assert stored["run_date"] == RUN_DATE and stored["run_timestamp"]
    assert stored["raw_objects_read"] == 10
    pedidos = stored["entities"]["pedidos"]
    assert (pedidos["rows_read"], pedidos["rows_consolidated"], pedidos["rows_accepted"],
            pedidos["rows_rejected"]) == (4, 3, 2, 1)
    assert pedidos["rows_corrected"] == 1
    assert stored["rules"]["R05"]["total"] == 2  # pedido 3 and the clickstream event
    assert stored["rules"]["R05"]["by_entity"]["pedidos"] == 1
    assert stored["rules"]["R06"]["total"] == 1
    assert report == stored


def test_running_twice_gives_byte_identical_curated_and_rejected(fake_s3):
    seed(fake_s3)
    quality_run.run(fake_s3, run_date=RUN_DATE)
    first = fake_s3.snapshot("curated/"), fake_s3.snapshot("rejected/")
    quality_run.run(fake_s3, run_date=RUN_DATE)
    second = fake_s3.snapshot("curated/"), fake_s3.snapshot("rejected/")
    assert first == second
    assert first[0] and first[1]


def test_rejected_is_replaced_not_accumulated_when_the_run_date_changes(fake_s3):
    seed(fake_s3)
    quality_run.run(fake_s3, run_date="2026-11-30")
    quality_run.run(fake_s3, run_date="2026-12-01")
    keys = [k for k in fake_s3.store if k.startswith("rejected/pedidos/")]
    assert keys == ["rejected/pedidos/fecha=2026-12-01/part-0000.parquet"]


def test_entity_option_processes_only_that_entity(fake_s3):
    seed(fake_s3)
    quality_run.run(fake_s3, run_date=RUN_DATE)
    before = fake_s3.snapshot("curated/detalle_pedido/")
    report = quality_run.run(fake_s3, run_date=RUN_DATE, entities=["pedidos"])
    assert list(report["entities"]) == ["pedidos"]
    assert fake_s3.snapshot("curated/detalle_pedido/") == before


def test_a_dependent_entity_alone_reads_its_parents_from_the_curated_zone(fake_s3):
    seed(fake_s3)
    quality_run.run(fake_s3, run_date=RUN_DATE, entities=["pedidos"])
    report = quality_run.run(fake_s3, run_date=RUN_DATE, entities=["detalle_pedido"])
    assert report["entities"]["detalle_pedido"]["rows_rejected"] == 1


def test_entity_without_raw_objects_is_reported_and_leaves_outputs_untouched(fake_s3):
    report = quality_run.run(fake_s3, run_date=RUN_DATE, entities=["categorias"])
    assert report["entities"]["categorias"]["status"] == "no_raw_data"
    assert not [k for k in fake_s3.store if k.startswith("curated/")]


def test_summary_is_printable_and_lists_every_rule():
    report = {"run_date": RUN_DATE, "run_timestamp": "t", "raw_objects_read": 1, "entities": {},
              "rules": {"R01": {"action": "reject", "description": "d", "total": 3, "by_entity": {"clickstream": 3}}}}
    text = quality_run.format_summary(report)
    assert "R01" in text and "reject" in text
