-- Question 1: share of the audience that continues and that drops between consecutive stages.
-- Rates are ratios of sums (never an average of daily or per-product rates).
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
SELECT "Transición", "Continúan (%)", round(100 - "Continúan (%)", 1) AS "Abandonan (%)"
FROM (
    SELECT 1 AS orden, 'Visita → carrito'    AS "Transición", round(100.0 * carrito  / nullif(visitas, 0), 1) AS "Continúan (%)" FROM base
    UNION ALL
    SELECT 2,          'Carrito → checkout',                  round(100.0 * checkout / nullif(carrito, 0), 1)                    FROM base
    UNION ALL
    SELECT 3,          'Checkout → compra',                   round(100.0 * compra   / nullif(checkout, 0), 1)                   FROM base
) transiciones
ORDER BY orden
