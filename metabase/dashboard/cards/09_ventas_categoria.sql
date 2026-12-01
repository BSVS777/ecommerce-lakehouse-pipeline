-- Context: sales by category. Same ROLLUP view, month level, summed over the selected months.
SELECT categoria                 AS "Categoría",
       sum(monto)::numeric(16,0) AS "Monto vendido (₡)",
       sum(unidades)::bigint     AS "Unidades"
FROM dw.v_cubo_ventas_rollup
WHERE nivel_tiempo = 'mes'
  AND nivel_categoria = 'categoria'
  [[AND categoria = {{categoria}}]]
  [[AND anio_mes = {{mes}}]]
GROUP BY categoria
ORDER BY "Monto vendido (₡)" DESC
