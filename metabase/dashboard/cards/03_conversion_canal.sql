-- Question 1 by channel. Reads the CUBE view at its finest level (channel x category) and
-- re-aggregates: sums of events first, rates after, so a category filter stays exact.
SELECT canal AS "Canal",
       round(100.0 * sum(agregados_carrito) / nullif(sum(visitas), 0), 1)         AS "Visita → carrito (%)",
       round(100.0 * sum(checkouts)         / nullif(sum(agregados_carrito), 0), 1) AS "Carrito → checkout (%)",
       round(100.0 * sum(compras_click)     / nullif(sum(checkouts), 0), 1)         AS "Checkout → compra (%)"
FROM dw.v_cubo_embudo_cube
WHERE nivel = 'canal_categoria'
  [[AND categoria = {{categoria}}]]
GROUP BY canal
ORDER BY canal
