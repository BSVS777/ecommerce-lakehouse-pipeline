-- OLAP cube over the star schema (database `dw`, schema `dw`). Applied by `python -m dw.run cube` and by the
-- `refresh_cube` task of the Airflow DAG, after the facts are loaded. Idempotent: views are CREATE OR REPLACE,
-- the materialized view and its index are IF NOT EXISTS (the refresh itself is done by dw/cube.py).
--
-- Reading the subtotal rows
--   ROLLUP and CUBE emit subtotal rows in which the rolled-up column is NULL. A real NULL can never be
--   confused with a subtotal because the dimensions have no NULL attributes, and GROUPING() is used anyway to
--   build the explicit `nivel_*` / `nivel` label columns. Filter on those labels, not on IS NULL.
--
-- Additivity (docs/decisions.md D-24, D-26)
--   `pedidos` of the fact is the number of distinct orders containing a product, so an order with two products
--   is counted once per product: it is NOT additive across products and categories. The cube therefore calls it
--   `pedidos_producto` (distinct (order, product) pairs), which adds up over every level of the cube, and never
--   exposes a column named `pedidos`. The number of orders is `despachos` of fact_despachos (dispatched orders).
--   Rates and averages are ratios of sums (never an average of averages), so they are correct at every level.

-- --- ROLLUP: time hierarchy (year > month > day) x category ------------------------------------------
-- Two ROLLUPs in one GROUP BY multiply: 4 time levels x 2 category levels = 8 grouping sets, from the day and
-- category row up to the grand total. `anio_mes` ('YYYY-MM') identifies the month inside the hierarchy.
-- Answers: sales (amount, units, order-product pairs) by day / month / year, overall and per category.
CREATE OR REPLACE VIEW dw.v_cubo_ventas_rollup AS
SELECT
    t.anio,
    t.anio_mes,
    t.fecha,
    p.categoria,
    CASE GROUPING(t.anio, t.anio_mes, t.fecha)
        WHEN 0 THEN 'dia' WHEN 1 THEN 'mes' WHEN 3 THEN 'anio' ELSE 'total'
    END AS nivel_tiempo,
    CASE GROUPING(p.categoria) WHEN 0 THEN 'categoria' ELSE 'total' END AS nivel_categoria,
    sum(f.monto)::numeric(16, 2)                                         AS monto,
    sum(f.unidades)::bigint                                              AS unidades,
    sum(f.pedidos)::bigint                                               AS pedidos_producto,
    round(sum(f.monto) / nullif(sum(f.unidades), 0), 2)                  AS precio_medio_unidad
FROM dw.fact_actividad_producto f
JOIN dw.dim_tiempo   t ON t.tiempo_sk   = f.tiempo_sk
JOIN dw.dim_producto p ON p.producto_sk = f.producto_sk
GROUP BY ROLLUP (t.anio, t.anio_mes, t.fecha), ROLLUP (p.categoria);

COMMENT ON VIEW dw.v_cubo_ventas_rollup IS
    'ROLLUP anio > mes > dia x categoria over fact_actividad_producto. Filter on nivel_tiempo / nivel_categoria. '
    'pedidos_producto = distinct (order, product) pairs, additive; it is not the number of orders.';

-- --- CUBE: channel x category --------------------------------------------------------------------------
-- Every combination of the two dimensions: (channel, category), channel alone, category alone, total.
-- Answers: the conversion funnel (visits -> cart -> checkout -> purchase click) by channel and category.
CREATE OR REPLACE VIEW dw.v_cubo_embudo_cube AS
SELECT
    c.canal,
    p.categoria,
    CASE GROUPING(c.canal, p.categoria)
        WHEN 0 THEN 'canal_categoria' WHEN 1 THEN 'canal' WHEN 2 THEN 'categoria' ELSE 'total'
    END AS nivel,
    sum(f.visitas)::bigint            AS visitas,
    sum(f.agregados_carrito)::bigint  AS agregados_carrito,
    sum(f.checkouts)::bigint          AS checkouts,
    sum(f.compras_click)::bigint      AS compras_click,
    round(sum(f.agregados_carrito)::numeric / nullif(sum(f.visitas), 0), 4)          AS tasa_visita_carrito,
    round(sum(f.checkouts)::numeric          / nullif(sum(f.agregados_carrito), 0), 4) AS tasa_carrito_checkout,
    round(sum(f.compras_click)::numeric      / nullif(sum(f.checkouts), 0), 4)        AS tasa_checkout_compra,
    round(sum(f.compras_click)::numeric      / nullif(sum(f.visitas), 0), 4)          AS tasa_visita_compra
FROM dw.fact_actividad_producto f
JOIN dw.dim_canal    c ON c.canal_sk    = f.canal_sk
JOIN dw.dim_producto p ON p.producto_sk = f.producto_sk
GROUP BY CUBE (c.canal, p.categoria);

COMMENT ON VIEW dw.v_cubo_embudo_cube IS
    'CUBE canal x categoria over fact_actividad_producto: funnel counts and conversion rates (ratios of sums). '
    'Filter on nivel (canal_categoria | canal | categoria | total).';

-- --- materialized view: dispatch performance per month, carrier and seller ------------------------------
-- Precomputed because it scans all of fact_despachos and joins four dimensions; Metabase reads it many times
-- and the DAG refreshes it once per run. The grain (month x carrier x seller) is the unique key that lets
-- REFRESH MATERIALIZED VIEW CONCURRENTLY run without blocking readers.
-- Average dispatch time = sum(horas_despacho) / sum(despachos) (D-20), so it can be re-aggregated from the
-- additive columns at any level (see v_despachos_rollup).
CREATE MATERIALIZED VIEW IF NOT EXISTS dw.mv_despachos_mes AS
SELECT
    t.anio_mes,
    m.mensajeria_sk,
    m.nombre                                   AS mensajeria,
    v.vendedor_sk,
    v.nombre                                   AS vendedor,
    sum(f.despachos)::bigint                   AS despachos,
    sum(f.entregas)::bigint                    AS entregas,
    sum(f.horas_despacho)::numeric(14, 2)      AS horas_despacho,
    coalesce(sum(f.horas_entrega), 0)::numeric(14, 2) AS horas_entrega,
    round(sum(f.horas_despacho) / sum(f.despachos), 2)               AS horas_despacho_promedio,
    round(sum(f.horas_entrega) / nullif(sum(f.entregas), 0), 2)      AS horas_entrega_promedio
FROM dw.fact_despachos f
JOIN dw.dim_tiempo     t ON t.tiempo_sk     = f.tiempo_sk
JOIN dw.dim_mensajeria m ON m.mensajeria_sk = f.mensajeria_sk
JOIN dw.dim_vendedor   v ON v.vendedor_sk   = f.vendedor_sk
GROUP BY t.anio_mes, m.mensajeria_sk, m.nombre, v.vendedor_sk, v.nombre
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_despachos_mes ON dw.mv_despachos_mes (anio_mes, mensajeria_sk, vendedor_sk);

COMMENT ON MATERIALIZED VIEW dw.mv_despachos_mes IS
    'Dispatch performance per month x carrier x seller from fact_despachos. Refreshed by the DAG (task refresh_cube); '
    'stale between refreshes. Averages are ratios of the additive columns.';

-- --- ROLLUP over the materialized view: month > carrier -------------------------------------------------
-- Averages are recomputed from the sums, so every level is exact. Answers: average dispatch / delivery time per
-- month and per carrier, and overall.
CREATE OR REPLACE VIEW dw.v_despachos_rollup AS
SELECT
    anio_mes,
    mensajeria,
    CASE GROUPING(anio_mes, mensajeria) WHEN 0 THEN 'mes_mensajeria' WHEN 1 THEN 'mes' ELSE 'total' END AS nivel,
    sum(despachos)::bigint        AS despachos,
    sum(entregas)::bigint         AS entregas,
    sum(horas_despacho)::numeric(14, 2) AS horas_despacho,
    sum(horas_entrega)::numeric(14, 2)  AS horas_entrega,
    round(sum(horas_despacho) / sum(despachos), 2)              AS horas_despacho_promedio,
    round(sum(horas_entrega) / nullif(sum(entregas), 0), 2)     AS horas_entrega_promedio
FROM dw.mv_despachos_mes
GROUP BY ROLLUP (anio_mes, mensajeria);

COMMENT ON VIEW dw.v_despachos_rollup IS
    'ROLLUP month > carrier over dw.mv_despachos_mes. Filter on nivel (mes_mensajeria | mes | total).';
