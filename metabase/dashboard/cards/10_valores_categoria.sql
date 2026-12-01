-- Values of the Categoría filter (dropdown), read when the dashboard is opened.
SELECT categoria
FROM dw.dim_producto
GROUP BY categoria
ORDER BY categoria
