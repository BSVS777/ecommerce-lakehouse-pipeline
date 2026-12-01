-- Question 1: where does the conversion funnel drop off? Events per stage over the activity fact.
-- Every column is additive, so any combination of the three filters is exact.
WITH base AS (
    SELECT sum(f.visitas)           AS visitas,
           sum(f.agregados_carrito) AS carrito,
           sum(f.checkouts)         AS checkout,
           sum(f.compras_click)     AS compra
    FROM dw.fact_actividad_producto f
    JOIN dw.dim_producto p ON p.producto_sk = f.producto_sk
    JOIN dw.dim_canal    c ON c.canal_sk    = f.canal_sk
    JOIN dw.dim_tiempo   t ON t.tiempo_sk   = f.tiempo_sk
    WHERE 1 = 1
      [[AND p.categoria = {{categoria}}]]
      [[AND c.canal = {{canal}}]]
      [[AND t.anio_mes = {{mes}}]]
)
SELECT etapa, eventos
FROM (
    SELECT 1 AS orden, '1. Visitas al producto'      AS etapa, visitas  AS eventos FROM base
    UNION ALL
    SELECT 2,          '2. Agregados al carrito',              carrito            FROM base
    UNION ALL
    SELECT 3,          '3. Inicios de checkout',               checkout           FROM base
    UNION ALL
    SELECT 4,          '4. Compras (clic de compra)',          compra             FROM base
) etapas
ORDER BY orden
