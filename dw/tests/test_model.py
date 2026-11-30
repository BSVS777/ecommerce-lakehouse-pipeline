"""Unit tests of the pure transformations (no database, no MinIO)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from dw import model

UNKNOWN = model.UNKNOWN_SK


def ts(text):
    return pd.Timestamp(text)


@pytest.fixture
def keys():
    """Natural key -> surrogate key maps, as the loader reads them from the dimensions."""
    return {
        "tiempo": {date(2026, 11, 2): 1, date(2026, 11, 3): 2, date(2026, 11, 4): 3},
        "producto": {1: 11, 2: 12},
        "vendedor": {5: 21, 6: 22},
        "canal": {"web": 31, "app": 32},
        "mensajeria": {1: 41, 2: 42},
    }


@pytest.fixture
def productos():
    return pd.DataFrame({"id": [1, 2], "vendedor_id": [5, 6]})


def clicks(*rows):
    """rows: (producto_id, canal, tipo, timestamp)."""
    return pd.DataFrame(
        [{"event_id": f"e{i}", "producto_id": p, "canal": c, "tipo": t, "ts": ts(when)}
         for i, (p, c, t, when) in enumerate(rows)]
    )


def lines(*rows):
    """rows: (pedido_id, producto_id, cantidad, subtotal)."""
    return pd.DataFrame(
        [{"id": i + 1, "pedido_id": o, "producto_id": p, "cantidad": q, "subtotal": s}
         for i, (o, p, q, s) in enumerate(rows)]
    )


def orders(*rows):
    """rows: (id, vendedor_id, canal, fecha_pedido)."""
    return pd.DataFrame(
        [{"id": i, "vendedor_id": v, "canal": c, "fecha_pedido": ts(f), "monto": 0.0} for i, v, c, f in rows]
    )


# --- dim_tiempo ---------------------------------------------------------------

def test_dim_tiempo_has_one_row_per_day_of_the_inclusive_range():
    dim = model.build_dim_tiempo(date(2026, 11, 27), date(2026, 11, 30))
    assert list(dim["fecha"]) == [date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 30)]
    assert dim["fecha"].is_unique


def test_dim_tiempo_attributes_of_a_monday():
    row = model.build_dim_tiempo(date(2026, 11, 30), date(2026, 11, 30)).iloc[0]
    assert (row["dia"], row["mes"], row["anio"], row["trimestre"]) == (30, 11, 2026, 4)
    assert (row["nombre_mes"], row["nombre_dia"], row["dia_semana"]) == ("Noviembre", "Lunes", 1)
    assert row["semana_iso"] == 49
    assert row["anio_mes"] == "2026-11"
    assert not row["es_fin_de_semana"]


def test_dim_tiempo_flags_saturday_and_sunday_as_weekend():
    dim = model.build_dim_tiempo(date(2026, 11, 27), date(2026, 11, 30)).set_index("fecha")
    assert dim.loc[date(2026, 11, 27), "es_fin_de_semana"] == False  # Friday  # noqa: E712
    assert dim.loc[date(2026, 11, 28), "es_fin_de_semana"] == True  # Saturday  # noqa: E712
    assert dim.loc[date(2026, 11, 29), "es_fin_de_semana"] == True  # Sunday  # noqa: E712
    assert dim.loc[date(2026, 11, 28), "nombre_dia"] == "Sábado"
    assert dim.loc[date(2026, 11, 29), "dia_semana"] == 7


def test_dim_tiempo_quarter_follows_the_month():
    dim = model.build_dim_tiempo(date(2026, 1, 1), date(2026, 12, 31)).set_index("fecha")
    assert dim.loc[date(2026, 3, 31), "trimestre"] == 1
    assert dim.loc[date(2026, 4, 1), "trimestre"] == 2
    assert dim.loc[date(2026, 9, 30), "trimestre"] == 3
    assert dim.loc[date(2026, 10, 1), "trimestre"] == 4


def test_dim_tiempo_rejects_a_reversed_range():
    with pytest.raises(ValueError):
        model.build_dim_tiempo(date(2026, 11, 30), date(2026, 11, 1))


def test_date_range_covers_every_date_column_of_the_sources():
    frames = {
        "pedidos": pd.DataFrame({"fecha_pedido": [ts("2026-09-05 10:00"), ts("2026-09-07 10:00")]}),
        "clickstream": pd.DataFrame({"ts": [ts("2026-09-01 00:01"), ts("2026-09-02 10:00")]}),
        "envios": pd.DataFrame({"fecha_despacho": [ts("2026-09-06 10:00")], "fecha_entrega": [ts("2026-09-10 08:00")]}),
    }
    assert model.date_range(frames) == (date(2026, 9, 1), date(2026, 9, 10))


# --- dimensions ---------------------------------------------------------------

def test_dim_producto_denormalizes_the_category_name():
    productos = pd.DataFrame({"id": [1, 2], "nombre": ["A", "B"], "categoria_id": [10, 99],
                              "precio": [100.0, 250.5], "activo": [True, False], "vendedor_id": [5, 6]})
    categorias = pd.DataFrame({"id": [10], "nombre": ["Hogar"]})
    dim = model.build_dim_producto(productos, categorias).set_index("producto_id")
    assert list(model.build_dim_producto(productos, categorias).columns) == model.DIM_COLUMNS["dim_producto"]
    assert dim.loc[1, "categoria"] == "Hogar"
    assert dim.loc[2, "categoria"] == "Desconocida"  # category missing in curated
    assert dim.loc[2, "precio_lista"] == 250.5
    assert not dim.loc[2, "activo"]


def test_dim_vendedor_never_carries_contact_data():
    vendedores = pd.DataFrame({"id": [5], "nombre": ["Verdugo SA"], "correo": ["ventas@x.example"],
                               "provincia": ["Heredia"], "created_at": [ts("2026-01-01")]})
    dim = model.build_dim_vendedor(vendedores)
    assert list(dim.columns) == ["vendedor_id", "nombre", "provincia"]
    assert "correo" not in dim.columns


def test_dim_canal_lists_web_and_app_plus_any_other_channel_seen():
    dim = model.build_dim_canal(pd.Series(["web", "web"]), pd.Series(["app"]))
    assert set(dim["canal"]) == {"web", "app"}
    assert dim["canal"].is_unique
    extra = model.build_dim_canal(pd.Series(["web", "kiosko"]), pd.Series([], dtype=object))
    assert set(extra["canal"]) == {"web", "app", "kiosko"}


def test_dim_mensajeria_keeps_name_and_coverage():
    dim = model.build_dim_mensajeria(pd.DataFrame({"mensajeria_id": [1, 2], "nombre": ["A", "B"], "cobertura": ["gam", "nacional"]}))
    assert list(dim.columns) == model.DIM_COLUMNS["dim_mensajeria"]
    assert len(dim) == 2


def test_person_data_columns_are_not_part_of_any_dimension_definition():
    for columns in model.DIM_COLUMNS.values():
        assert not {"correo", "direccion", "comprador_id"} & set(columns)


# --- fact_actividad_producto --------------------------------------------------

def activity(click_rows=(), line_rows=(), order_rows=(), productos_df=None, key_maps=None):
    return model.build_fact_actividad(clicks(*click_rows) if click_rows else clicks_empty(),
                                      lines(*line_rows) if line_rows else lines_empty(),
                                      orders(*order_rows) if order_rows else orders_empty(),
                                      productos_df, key_maps)


def clicks_empty():
    return pd.DataFrame(columns=["event_id", "producto_id", "canal", "tipo", "ts"])


def lines_empty():
    return pd.DataFrame(columns=["id", "pedido_id", "producto_id", "cantidad", "subtotal"])


def orders_empty():
    return pd.DataFrame(columns=["id", "vendedor_id", "canal", "fecha_pedido", "monto"])


def test_funnel_events_are_counted_per_day_product_and_channel(keys, productos):
    fact = activity(
        click_rows=[
            (1, "web", "view", "2026-11-02 10:00"), (1, "web", "view", "2026-11-02 11:00"),
            (1, "web", "view", "2026-11-02 12:00"), (1, "web", "add_to_cart", "2026-11-02 12:05"),
            (1, "web", "add_to_cart", "2026-11-02 13:00"), (1, "web", "checkout", "2026-11-02 13:10"),
            (1, "web", "purchase", "2026-11-02 13:20"),
            (1, "app", "view", "2026-11-02 09:00"),  # same product, other channel
            (1, "web", "view", "2026-11-03 09:00"),  # same product, next day
        ],
        productos_df=productos, key_maps=keys,
    )
    row = fact[(fact.tiempo_sk == 1) & (fact.canal_sk == 31)].iloc[0]
    assert (row.visitas, row.agregados_carrito, row.checkouts, row.compras_click) == (3, 2, 1, 1)
    assert (row.pedidos, row.unidades, row.monto) == (0, 0, 0)
    assert len(fact) == 3
    assert fact[(fact.tiempo_sk == 1) & (fact.canal_sk == 32)].iloc[0].visitas == 1


def test_sales_come_from_order_lines_dated_and_channelled_by_their_order(keys, productos):
    fact = activity(
        line_rows=[(1, 1, 2, 200.0), (1, 2, 1, 100.0), (2, 1, 1, 100.0)],
        order_rows=[(1, 5, "web", "2026-11-02 10:00"), (2, 5, "app", "2026-11-03 09:30")],
        productos_df=productos, key_maps=keys,
    ).set_index(["tiempo_sk", "producto_sk", "canal_sk"])
    a = fact.loc[(1, 11, 31)]
    assert (a.pedidos, a.unidades, a.monto) == (1, 2, 200.0)
    b = fact.loc[(1, 12, 31)]
    assert (b.pedidos, b.unidades, b.monto) == (1, 1, 100.0)
    c = fact.loc[(2, 11, 32)]
    assert (c.pedidos, c.unidades, c.monto) == (1, 1, 100.0)
    assert (a.visitas, a.compras_click) == (0, 0)


def test_clicks_and_sales_of_the_same_grain_share_one_row(keys, productos):
    fact = activity(
        click_rows=[(1, "web", "view", "2026-11-02 10:00"), (1, "web", "purchase", "2026-11-02 10:30")],
        line_rows=[(1, 1, 3, 300.0)],
        order_rows=[(1, 5, "web", "2026-11-02 10:30")],
        productos_df=productos, key_maps=keys,
    )
    assert len(fact) == 1
    row = fact.iloc[0]
    assert (row.visitas, row.compras_click, row.pedidos, row.unidades, row.monto) == (1, 1, 1, 3, 300.0)


def test_grain_is_unique_and_measures_are_additive(keys, productos):
    click_rows = [(p, c, t, f"2026-11-0{d} 10:00")
                  for p in (1, 2) for c in ("web", "app") for t in ("view", "view", "add_to_cart") for d in (2, 3)]
    line_rows = [(1, 1, 2, 200.0), (1, 2, 1, 100.0), (2, 1, 1, 100.0), (3, 2, 4, 400.0)]
    order_rows = [(1, 5, "web", "2026-11-02 10:00"), (2, 5, "app", "2026-11-03 10:00"), (3, 6, "web", "2026-11-03 11:00")]
    fact = activity(click_rows, line_rows, order_rows, productos, keys)
    assert not fact.duplicated(model.ACTIVIDAD_GRAIN).any()
    assert fact.visitas.sum() == sum(1 for r in click_rows if r[2] == "view")
    assert fact.agregados_carrito.sum() == sum(1 for r in click_rows if r[2] == "add_to_cart")
    assert fact.unidades.sum() == 8
    assert fact.monto.sum() == pytest.approx(800.0)
    assert fact.pedidos.sum() == 4  # one per (order, product) pair, see docs/dw-model.md


def test_seller_is_the_one_of_the_product(keys, productos):
    # The order says seller 6 but product 1 belongs to seller 5: the product wins.
    fact = activity(
        line_rows=[(1, 1, 1, 100.0)], order_rows=[(1, 6, "web", "2026-11-02 10:00")],
        productos_df=productos, key_maps=keys,
    )
    assert fact.iloc[0].vendedor_sk == 21


def test_unknown_product_maps_to_the_unknown_member(keys, productos):
    fact = activity(
        click_rows=[(999, "web", "view", "2026-11-02 10:00")],
        productos_df=productos, key_maps=keys,
    )
    row = fact.iloc[0]
    assert (row.producto_sk, row.vendedor_sk) == (UNKNOWN, UNKNOWN)
    assert row.visitas == 1


def test_unknown_products_collapse_without_double_counting_the_order(keys, productos):
    # Two different unknown products in one order become ONE member row: still one order.
    fact = activity(
        click_rows=[(998, "web", "view", "2026-11-02 10:00"), (999, "web", "view", "2026-11-02 10:01")],
        line_rows=[(1, 998, 1, 50.0), (1, 999, 2, 70.0)],
        order_rows=[(1, 5, "web", "2026-11-02 10:00")],
        productos_df=productos, key_maps=keys,
    )
    assert len(fact) == 1
    row = fact.iloc[0]
    assert row.producto_sk == UNKNOWN
    assert (row.visitas, row.pedidos, row.unidades, row.monto) == (2, 1, 3, 120.0)


def test_unknown_channel_maps_to_the_unknown_member(keys, productos):
    fact = activity(click_rows=[(1, "kiosko", "view", "2026-11-02 10:00")], productos_df=productos, key_maps=keys)
    assert fact.iloc[0].canal_sk == UNKNOWN


def test_unexpected_event_type_is_an_error_not_a_silent_drop(keys, productos):
    with pytest.raises(ValueError, match="refund"):
        activity(click_rows=[(1, "web", "refund", "2026-11-02 10:00")], productos_df=productos, key_maps=keys)


def test_a_date_missing_from_dim_tiempo_is_an_error(keys, productos):
    with pytest.raises(LookupError, match="2026-12-25"):
        activity(click_rows=[(1, "web", "view", "2026-12-25 10:00")], productos_df=productos, key_maps=keys)


def test_empty_sources_give_an_empty_fact_with_the_full_column_list(keys, productos):
    fact = activity(productos_df=productos, key_maps=keys)
    assert fact.empty
    assert list(fact.columns) == model.FACT_COLUMNS["fact_actividad_producto"]


def test_activity_columns_and_types_match_the_table(keys, productos):
    fact = activity(click_rows=[(1, "web", "view", "2026-11-02 10:00")], line_rows=[(1, 1, 1, 99.5)],
                    order_rows=[(1, 5, "web", "2026-11-02 10:00")], productos_df=productos, key_maps=keys)
    assert list(fact.columns) == model.FACT_COLUMNS["fact_actividad_producto"]
    for column in fact.columns:
        if column != "monto":
            assert np.issubdtype(fact[column].dtype, np.integer), column


# --- fact_despachos -------------------------------------------------------------

def shipments(*rows):
    """rows: (pedido_id, mensajeria_id, fecha_despacho, fecha_entrega or None)."""
    return pd.DataFrame(
        [{"pedido_id": o, "mensajeria_id": m, "fecha_despacho": ts(d),
          "fecha_entrega": ts(e) if e else pd.NaT, "estado": "x"} for o, m, d, e in rows]
    )


def test_dispatch_hours_are_measured_from_order_to_dispatch_and_dispatch_to_delivery(keys):
    fact = model.build_fact_despachos(
        shipments((1, 1, "2026-11-02 16:30", "2026-11-04 16:30"), (2, 2, "2026-11-03 10:00", None)),
        orders((1, 5, "web", "2026-11-02 10:00"), (2, 6, "app", "2026-11-03 02:00")),
        keys,
    ).set_index("pedido_id")
    first = fact.loc[1]
    assert first.horas_despacho == 6.5
    assert first.horas_entrega == 48.0
    assert (first.despachos, first.entregas) == (1, 1)
    second = fact.loc[2]
    assert second.horas_despacho == 8.0
    assert pd.isna(second.horas_entrega)  # not delivered yet
    assert (second.despachos, second.entregas) == (1, 0)


def test_dispatch_row_is_keyed_by_dispatch_date_seller_channel_and_carrier(keys):
    fact = model.build_fact_despachos(
        shipments((1, 2, "2026-11-03 10:00", None)),
        orders((1, 6, "app", "2026-11-02 10:00")),
        keys,
    )
    row = fact.iloc[0]
    assert (row.tiempo_sk, row.vendedor_sk, row.canal_sk, row.mensajeria_sk) == (2, 22, 32, 42)
    assert list(fact.columns) == model.FACT_COLUMNS["fact_despachos"]


def test_dispatch_grain_is_one_row_per_order_and_hours_are_additive(keys):
    fact = model.build_fact_despachos(
        shipments((1, 1, "2026-11-02 12:00", "2026-11-03 12:00"), (2, 1, "2026-11-02 14:00", "2026-11-03 20:00"),
                  (3, 2, "2026-11-03 09:00", None)),
        orders((1, 5, "web", "2026-11-02 10:00"), (2, 5, "web", "2026-11-02 10:00"), (3, 6, "app", "2026-11-03 03:00")),
        keys,
    )
    assert fact.pedido_id.is_unique
    assert fact.despachos.sum() == 3
    assert fact.horas_despacho.sum() == pytest.approx(2 + 4 + 6)
    # an average is always sum / count, never an average of averages
    assert fact.horas_entrega.sum() / fact.entregas.sum() == pytest.approx((24 + 30) / 2)


def test_unknown_carrier_maps_to_the_unknown_member(keys):
    fact = model.build_fact_despachos(
        shipments((1, 77, "2026-11-02 12:00", None)), orders((1, 5, "web", "2026-11-02 10:00")), keys
    )
    assert fact.iloc[0].mensajeria_sk == UNKNOWN


def test_shipment_without_a_curated_order_is_not_loaded(keys):
    # Quality (R09) already rejects these; if one slips through, validation must see the missing row.
    fact = model.build_fact_despachos(
        shipments((1, 1, "2026-11-02 12:00", None), (9, 1, "2026-11-02 12:00", None)),
        orders((1, 5, "web", "2026-11-02 10:00")), keys,
    )
    assert list(fact.pedido_id) == [1]
