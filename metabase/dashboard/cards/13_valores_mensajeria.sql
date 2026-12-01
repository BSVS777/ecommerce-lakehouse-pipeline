-- Values of the Mensajería filter (dropdown); the unknown member is not offered.
SELECT nombre AS mensajeria
FROM dw.dim_mensajeria
WHERE mensajeria_sk > 0
ORDER BY nombre
