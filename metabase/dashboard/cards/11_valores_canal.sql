-- Values of the Canal filter (dropdown); the unknown member is not offered.
SELECT canal
FROM dw.dim_canal
WHERE canal_sk > 0
ORDER BY canal
