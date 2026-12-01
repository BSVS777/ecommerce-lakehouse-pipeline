-- Context: monthly sales trend. Reads the ROLLUP view at its month level and sums the
-- category rows, which is exact because amount and units are additive.
SELECT anio_mes                  AS "Mes",
       sum(monto)::numeric(16,0) AS "Monto vendido (₡)",
       sum(unidades)::bigint     AS "Unidades"
FROM dw.v_cubo_ventas_rollup
WHERE nivel_tiempo = 'mes'
  AND nivel_categoria = 'categoria'
  [[AND categoria = {{categoria}}]]
  [[AND anio_mes = {{mes}}]]
GROUP BY anio_mes
ORDER BY anio_mes
