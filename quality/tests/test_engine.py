"""Engine behaviour: accounting, determinism, registry extension, partitioning."""
import pandas as pd
import pytest

from quality import registry
from quality.engine import Context, partition_dates, process_entity
from quality.entities import ENTITIES
from quality.registry import CORRECT, FLAG, REJECT, rule

from .conftest import detalle, evento, pedido


def test_every_row_read_is_either_collapsed_accepted_or_rejected():
    rows = [pedido(1), pedido(1), pedido(2, monto=0), pedido(3, canal="WEB ")]
    result = process_entity(pd.DataFrame(rows), "pedidos", Context())
    collapsed = result.rows_read - result.rows_consolidated
    assert collapsed == 1
    assert result.rows_consolidated == len(result.curated) + len(result.rejected)
    assert (result.rows_read, len(result.curated), len(result.rejected)) == (4, 2, 1)


def test_processing_is_deterministic():
    rows = [pedido(i, monto=(i % 3) - 1, canal=" WEB" if i % 2 else "app") for i in range(1, 30)]
    first = process_entity(pd.DataFrame(rows), "pedidos", Context())
    second = process_entity(pd.DataFrame(rows), "pedidos", Context())
    pd.testing.assert_frame_equal(first.curated, second.curated)
    pd.testing.assert_frame_equal(first.rejected, second.rejected)
    assert first.rule_counts == second.rule_counts


def test_a_new_rule_is_picked_up_by_the_runner_without_touching_the_engine():
    @rule("R99", "pedidos", REJECT, "Dummy: estado cancelado", motivo="Pedido cancelado (regla de prueba)")
    def no_cancelados(df, ctx):
        return df["estado"] == "cancelado"

    result = process_entity(pd.DataFrame([pedido(1), pedido(2, estado="cancelado")]), "pedidos", Context())
    assert result.curated["id"].tolist() == [1]
    assert result.rejected["rule_id"].tolist() == ["R99"]
    assert result.rejected["motivo"].tolist() == ["Pedido cancelado (regla de prueba)"]
    assert result.rule_counts["R99"] == 1


def test_a_new_correct_rule_may_modify_values_in_place():
    @rule("R98", "pedidos", CORRECT, "Dummy: estado en minusculas")
    def estado_lower(df, ctx):
        fixed = df["estado"].str.lower()
        changed = fixed != df["estado"]
        df["estado"] = fixed
        return changed

    result = process_entity(pd.DataFrame([pedido(1, estado="ENTREGADO"), pedido(2)]), "pedidos", Context())
    assert set(result.curated["estado"]) == {"entregado"}
    assert result.rule_counts["R98"] == 1


def test_duplicate_rule_id_is_refused():
    with pytest.raises(ValueError, match="R02"):
        rule("R02", "pedidos", REJECT, "again", motivo="x")(lambda df, ctx: df["id"] < 0)


def test_reject_rule_requires_a_motivo_and_action_must_be_known():
    with pytest.raises(ValueError, match="motivo"):
        rule("R97", "pedidos", REJECT, "no motivo")(lambda df, ctx: df["id"] < 0)
    with pytest.raises(ValueError, match="action"):
        rule("R96", "pedidos", "delete", "bad action", motivo="x")(lambda df, ctx: df["id"] < 0)


def test_unknown_entity_in_a_rule_is_refused():
    with pytest.raises(ValueError, match="entity"):
        rule("R95", "nope", REJECT, "bad entity", motivo="x")(lambda df, ctx: df["id"] < 0)


def test_registered_rules_are_documented_and_cover_all_three_actions():
    rules = list(registry.REGISTRY.values())
    assert len(rules) >= 6
    assert {r.action for r in rules} == {REJECT, CORRECT, FLAG}
    for r in rules:
        assert r.description and r.entities
        assert set(r.entities) <= set(ENTITIES)
        if r.action == REJECT:
            assert r.motivo


def test_partition_dates_use_the_business_date():
    pedidos = process_entity(pd.DataFrame([pedido(1, fecha_pedido="2026-11-02T23:59:59.000"),
                                           pedido(2, fecha_pedido="2026-11-03T00:00:01.000")]), "pedidos", Context())
    assert partition_dates("pedidos", pedidos.curated, Context()).tolist() == ["2026-11-02", "2026-11-03"]
    ctx = Context(curated={"pedidos": pedidos.curated})
    children = process_entity(pd.DataFrame([detalle(1, pedido_id=2), detalle(2, pedido_id=1)]), "detalle_pedido", ctx)
    assert sorted(partition_dates("detalle_pedido", children.curated, ctx)) == ["2026-11-02", "2026-11-03"]
    events = process_entity(pd.DataFrame([evento("a", ts="2026-10-31T23:59:59Z")]), "clickstream", Context())
    assert partition_dates("clickstream", events.curated, Context()).tolist() == ["2026-10-31"]


def test_reference_entities_are_not_partitioned():
    assert ENTITIES["categorias"].partitioned is False
    assert ENTITIES["pedidos"].partitioned is True
