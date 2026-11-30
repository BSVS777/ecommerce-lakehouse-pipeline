"""One test group per quality rule, on tiny frames. Each rule is exercised
through the same engine the pipeline uses, so id, motivo and counts are checked."""
import pandas as pd

from quality.engine import Context, process_entity

from .conftest import comprador, detalle, envio, evento, pago, pedido, resena


def run(entity, rows, **curated):
    """Process raw-like rows; `curated` holds reference frames of earlier entities."""
    ctx = Context(curated={name: pd.DataFrame(frame) for name, frame in curated.items()})
    return process_entity(pd.DataFrame(rows), entity, ctx)


def pedidos_ref(*ids):
    return {"pedidos": {"id": list(ids), "fecha_pedido": pd.to_datetime(["2026-11-02"] * len(ids))}}


def test_r01_duplicate_event_id_is_rejected_keeping_the_first():
    result = run("clickstream", [evento("a", tipo="view"), evento("a", tipo="purchase"), evento("b")])
    assert sorted(result.curated["event_id"]) == ["a", "b"]
    assert result.curated.set_index("event_id").loc["a", "tipo"] == "view"
    assert result.rejected["rule_id"].tolist() == ["R01"]
    assert result.rule_counts["R01"] == 1
    assert result.rejected["motivo"].iloc[0]


def test_r02_non_positive_monto_is_rejected():
    result = run("pedidos", [pedido(1, monto=0), pedido(2, monto=-5.0), pedido(3, monto=10.0)])
    assert result.curated["id"].tolist() == [3]
    assert sorted(result.rejected["id"]) == [1, 2]
    assert set(result.rejected["rule_id"]) == {"R02"}
    assert result.rule_counts["R02"] == 2


def test_r03_puntaje_outside_1_to_5_is_rejected():
    result = run("resenas", [resena(i, puntaje=p) for i, p in enumerate([0, 1, 5, 6], start=1)],
                 productos={"id": [1]})
    assert sorted(result.curated["puntaje"]) == [1, 5]
    assert sorted(result.rejected["puntaje"]) == [0, 6]
    assert set(result.rejected["rule_id"]) == {"R03"}


def test_r04_entrega_before_despacho_is_rejected_but_null_and_equal_pass():
    result = run(
        "envios",
        [
            envio(1, fecha_entrega="2026-11-01T08:00:00"),  # before dispatch
            envio(2, fecha_entrega=None),  # not delivered yet
            envio(3, fecha_entrega="2026-11-02T08:00:00"),  # same instant
        ],
        **pedidos_ref(1, 2, 3),
    )
    assert result.rejected["pedido_id"].tolist() == [1]
    assert result.rejected["rule_id"].tolist() == ["R04"]
    assert sorted(result.curated["pedido_id"]) == [2, 3]


def test_r05_canal_is_trimmed_lowercased_and_corrections_counted():
    result = run("pedidos", [pedido(1, canal="WEB "), pedido(2, canal=" web"), pedido(3, canal="App"),
                             pedido(4, canal="app")])
    assert set(result.curated["canal"]) == {"web", "app"}
    assert result.rule_counts["R05"] == 3  # the already-clean row is not a correction
    assert result.rejected.empty


def test_r05_also_applies_to_clickstream():
    result = run("clickstream", [evento("a", canal=" APP"), evento("b", canal="web")])
    assert set(result.curated["canal"]) == {"app", "web"}
    assert result.rule_counts["R05"] == 1


def test_r06_invalid_correo_is_flagged_and_the_row_is_kept():
    result = run(
        "compradores",
        [
            comprador(1, correo="ok@example.com"),
            comprador(2, correo="no-at.example.com"),
            comprador(3, correo="two@@example.com"),
            comprador(4, correo="nodot@example"),
        ],
    )
    flags = result.curated.set_index("id")["flag_correo_invalido"].to_dict()
    assert flags == {1: False, 2: True, 3: True, 4: True}
    assert result.rule_counts["R06"] == 3
    assert result.rejected.empty


def test_r07_review_of_unknown_producto_is_rejected():
    result = run("resenas", [resena(1, producto_id=1), resena(2, producto_id=999)], productos={"id": [1, 2]})
    assert result.curated["_id"].tolist() == [1]
    assert result.rejected["_id"].tolist() == [2]
    assert result.rejected["rule_id"].tolist() == ["R07"]


def test_r08_keeps_the_latest_version_regardless_of_raw_order():
    newer, older = "2026-11-02T12:00:00.000", "2026-11-02T10:00:00.000"
    result = run("pedidos", [pedido(1, estado="entregado", updated_at=newer),
                             pedido(1, estado="pendiente", updated_at=older), pedido(2)])
    assert result.curated.set_index("id").loc[1, "estado"] == "entregado"
    assert len(result.curated) == 2
    assert result.rows_read == 3 and result.rows_consolidated == 2
    assert result.rule_counts["R08"] == 1


def test_r08_without_version_column_keeps_the_last_snapshot():
    # resenas have no updated_at: the later raw object (snapshot) wins.
    first, last = resena(1, puntaje=3), resena(1, puntaje=5)
    result = run("resenas", [first, last], productos={"id": [1]})
    assert result.curated["puntaje"].tolist() == [5]


def test_r09_children_of_a_rejected_or_missing_pedido_are_rejected():
    pedidos = run("pedidos", [pedido(1), pedido(2, monto=0)])
    ref = {"pedidos": pedidos.curated}
    detalles = run("detalle_pedido", [detalle(1, pedido_id=1), detalle(2, pedido_id=2), detalle(3, pedido_id=77)], **ref)
    assert detalles.curated["id"].tolist() == [1]
    assert sorted(detalles.rejected["id"]) == [2, 3]
    assert set(detalles.rejected["rule_id"]) == {"R09"}
    pagos = run("pagos", [pago(1, pedido_id=1), pago(2, pedido_id=2)], **ref)
    assert pagos.rejected["id"].tolist() == [2]
    envios = run("envios", [envio(1), envio(2)], **ref)
    assert envios.rejected["pedido_id"].tolist() == [2]


def test_r10_missing_required_field_or_unparseable_date_is_rejected():
    result = run("pedidos", [pedido(1), pedido(2, comprador_id=None), pedido(3, fecha_pedido="not-a-date")])
    assert result.curated["id"].tolist() == [1]
    assert sorted(result.rejected["id"]) == [2, 3]
    assert set(result.rejected["rule_id"]) == {"R10"}


def test_r11_canal_that_cannot_be_normalised_is_rejected():
    result = run("pedidos", [pedido(1, canal="web"), pedido(2, canal="tienda")])
    assert result.curated["id"].tolist() == [1]
    assert result.rejected["rule_id"].tolist() == ["R11"]


def test_a_row_is_rejected_once_by_the_first_rule_that_fires():
    # puntaje 0 (R03) and unknown producto (R07): only R03 is recorded.
    result = run("resenas", [resena(1, puntaje=0, producto_id=999)], productos={"id": [1]})
    assert result.rejected["rule_id"].tolist() == ["R03"]


def test_rejected_rows_keep_original_columns_plus_rule_and_motivo():
    result = run("pedidos", [pedido(1, monto=-1)])
    assert {"id", "monto", "canal", "rule_id", "motivo", "raw_object"} <= set(result.rejected.columns)
    assert not any(c.startswith("_") for c in result.curated.columns)
