-- Values of the Mes filter (dropdown), as AAAA-MM.
SELECT anio_mes AS mes
FROM dw.dim_tiempo
GROUP BY anio_mes
ORDER BY anio_mes
