-- Question 2: products that are viewed a lot and sold little.
-- "Viewed a lot" = visits in the top quartile of the products under the current filters;
-- "sold little" = lowest units per 100 visits. Units and visits are additive, the rate is a ratio of sums.
WITH productos AS (
    SELECT p.producto_id, p.nombre, p.categoria,
           sum(f.visitas)  AS visitas,
           sum(f.unidades) AS unidades
    FROM dw.fact_actividad_producto f
    JOIN dw.dim_producto p ON p.producto_sk = f.producto_sk
    JOIN dw.dim_canal    c ON c.canal_sk    = f.canal_sk
    JOIN dw.dim_tiempo   t ON t.tiempo_sk   = f.tiempo_sk
    WHERE 1 = 1
      [[AND p.categoria = {{categoria}}]]
      [[AND c.canal = {{canal}}]]
      [[AND t.anio_mes = {{mes}}]]
    GROUP BY p.producto_id, p.nombre, p.categoria
)
SELECT nombre    AS "Producto",
       categoria AS "Categoría",
       visitas   AS "Visitas",
       unidades  AS "Unidades vendidas",
       round(100.0 * unidades / nullif(visitas, 0), 2) AS "Unidades por 100 visitas"
FROM productos
WHERE visitas >= (SELECT percentile_cont(0.75) WITHIN GROUP (ORDER BY visitas) FROM productos)
ORDER BY "Unidades por 100 visitas" ASC, visitas DESC
LIMIT 15
