-- Question 2 in one picture: every product as a point (visits against units sold).
-- Points far to the right and low are the products that attract visits and do not sell.
SELECT p.nombre                AS "Producto",
       sum(f.visitas)::bigint  AS "Visitas",
       sum(f.unidades)::bigint AS "Unidades vendidas"
FROM dw.fact_actividad_producto f
JOIN dw.dim_producto p ON p.producto_sk = f.producto_sk
JOIN dw.dim_canal    c ON c.canal_sk    = f.canal_sk
JOIN dw.dim_tiempo   t ON t.tiempo_sk   = f.tiempo_sk
WHERE 1 = 1
  [[AND p.categoria = {{categoria}}]]
  [[AND c.canal = {{canal}}]]
  [[AND t.anio_mes = {{mes}}]]
GROUP BY p.producto_id, p.nombre
ORDER BY "Visitas" DESC
