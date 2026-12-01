-- Question 3: which sellers dispatch slowly? Average hours from order to dispatch per seller.
-- Read from the materialized view; the average is the ratio of the summed hours to the summed
-- dispatches (D-20), and only sellers with at least 10 dispatched orders are ranked so a single
-- late order cannot make a seller look slow.
SELECT vendedor AS "Vendedor",
       round(sum(horas_despacho) / sum(despachos), 1) AS "Horas promedio hasta despacho",
       sum(despachos)::bigint AS "Pedidos despachados"
FROM dw.mv_despachos_mes
WHERE 1 = 1
  [[AND anio_mes = {{mes}}]]
  [[AND mensajeria = {{mensajeria}}]]
GROUP BY vendedor_sk, vendedor
HAVING sum(despachos) >= 10
ORDER BY "Horas promedio hasta despacho" DESC
LIMIT 10
