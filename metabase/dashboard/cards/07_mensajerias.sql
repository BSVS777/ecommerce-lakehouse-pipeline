-- Question 3 by carrier: dispatch and delivery times per carrier. Averages are ratios of the
-- summed hours to the summed dispatches (or deliveries), never an average of averages.
SELECT mensajeria AS "Mensajería",
       round(sum(horas_despacho) / sum(despachos), 1)            AS "Horas promedio hasta despacho",
       round(sum(horas_entrega) / nullif(sum(entregas), 0), 1)   AS "Horas promedio hasta entrega",
       sum(despachos)::bigint                                    AS "Pedidos despachados"
FROM dw.mv_despachos_mes
WHERE 1 = 1
  [[AND anio_mes = {{mes}}]]
  [[AND mensajeria = {{mensajeria}}]]
GROUP BY mensajeria_sk, mensajeria
ORDER BY "Horas promedio hasta despacho" DESC
