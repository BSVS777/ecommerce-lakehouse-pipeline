# Hoja de decisiones: marketplace (Grupo 12)

Preparada el 01/12/2026 a partir del dashboard de Metabase ([`README`](../README.md#dashboard-metabase), definiciones en `metabase/dashboard/`).

**Origen de las cifras.** Los datos son **sintéticos**: los genera un programa con semilla fija (417230865) y no son ventas reales. El almacén cubre del 01/09/2026 al 29/11/2026 y fue cargado el 01/12/2026 (`quality`, `dw` y `python -m dw.run cube`); las cifras de esta hoja se consultaron en ese estado. Las visitas y demás eventos del clickstream siguen creciendo mientras el productor está encendido, así que una recarga posterior puede cambiarlas en unas pocas unidades (los hallazgos 2 y 3 no dependen de ello). Cada cifra se obtuvo con la consulta SQL indicada, ejecutada con el rol de solo lectura `bi_lector` sobre el esquema `dw`; los mismos números se ven en el dashboard.

Convenciones: las tasas son razón de sumas (nunca promedio de promedios); "pedidos despachados" cuenta pedidos con envío (7,421), no pedidos realizados.

---

## Hallazgo 1. El embudo se cae sobre todo antes del carrito, y por igual en los dos canales

**Pregunta del caso:** ¿en qué etapa se pierde la conversión?

| Etapa | Eventos | Continúan | Abandonan |
|---|---:|---:|---:|
| Visitas al producto | 76,261 | | |
| Agregados al carrito | 18,915 | 24.8 % | 75.2 % |
| Inicios de checkout | 10,734 | 56.7 % | 43.3 % |
| Compras (clic de compra) | 3,282 | 30.6 % | 69.4 % |

- La conversión de punta a punta es 4.30 % (3,282 de 76,261).
- Tres de cada cuatro visitas no llegan al carrito, y 69.4 % de quienes inician el checkout no compran: son las dos pérdidas relevantes.
- Por canal el patrón es el mismo: visita a carrito 24.8 % en `app` y 24.8 % en `web`; carrito a checkout 56.4 % y 57.0 %; checkout a compra 30.3 % y 30.8 %. El problema no es de un canal.

**Consulta** (tarjetas "Embudo de conversión" y "Abandono entre etapas"):

```sql
SELECT sum(visitas), sum(agregados_carrito), sum(checkouts), sum(compras_click),
       round(100.0 * sum(agregados_carrito) / sum(visitas), 1),
       round(100.0 * sum(checkouts) / sum(agregados_carrito), 1),
       round(100.0 * sum(compras_click) / sum(checkouts), 1)
FROM dw.fact_actividad_producto;
-- por canal: dw.v_cubo_embudo_cube WHERE nivel = 'canal_categoria' GROUP BY canal (tasas como razón de sumas)
```

**Acción recomendada:** priorizar dos pruebas A/B: (a) la página de producto (precio, costo y plazo de envío visibles, botón de carrito) para subir el paso visita a carrito, y (b) el checkout (menos pasos, medios de pago, recordatorio de carrito abandonado) para el paso checkout a compra. Medir cada prueba con la misma tasa del dashboard, filtrando por canal.

**Limitación:** el embudo cuenta **eventos**, no personas ni sesiones: un mismo visitante que ve diez veces un producto cuenta diez visitas, lo que sesga hacia abajo la tasa visita a carrito. Además, las 3,282 compras por clic no coinciden con los pedidos del sistema transaccional (7,995 aceptados) porque el generador de clickstream y el de pedidos son independientes; la hoja usa el embudo solo para comparar etapas, no para estimar ventas.

---

## Hallazgo 2. Ocho productos muy visitados casi no se venden

**Pregunta del caso:** ¿qué productos tienen muchas visitas y pocas ventas?

Los ocho productos con peor tasa de unidades por 100 visitas entre los del cuartil superior de visitas (percentil 75 o más, unas 173 visitas en el periodo). Es un ranking, no un umbral: en este periodo los ocho quedaron por debajo de 1 unidad por 100 visitas, y la tarjeta del dashboard muestra los 15 peores:

| Producto | Categoría | Visitas | Unidades | Unidades por 100 visitas |
|---|---|---:|---:|---:|
| Vestido Lite Nimbus | Ropa | 957 | 0 | 0.00 |
| Peluche Smart Zenit | Juguetes | 784 | 2 | 0.26 |
| Telefono Smart Nimbus | Electronica | 1,085 | 3 | 0.28 |
| Vestido Max Zenit | Ropa | 785 | 3 | 0.38 |
| Almohada Classic Volta | Hogar | 1,032 | 5 | 0.48 |
| Cama Smart Lumen | Mascotas | 856 | 5 | 0.58 |
| Peluche Lite Nimbus | Juguetes | 1,016 | 6 | 0.59 |
| Audifonos Plus Nimbus | Electronica | 1,022 | 8 | 0.78 |

- En conjunto concentran 7,537 visitas (9.9 % de todas las visitas) y venden 32 unidades: 0.42 unidades por 100 visitas, contra **20.18** del catálogo completo (15,386 unidades en 76,261 visitas).
- Si convirtieran como el promedio, venderían unas 1,521 unidades (7,537 x 20.18 %), unas 1,489 más que las 32 actuales. Es un tope de referencia, no un pronóstico.

**Consulta** (tarjeta "Productos muy visitados con pocas ventas"):

```sql
WITH p AS (
  SELECT dp.producto_id, dp.nombre, dp.categoria, sum(f.visitas) AS v, sum(f.unidades) AS u
  FROM dw.fact_actividad_producto f JOIN dw.dim_producto dp ON dp.producto_sk = f.producto_sk
  GROUP BY dp.producto_id, dp.nombre, dp.categoria)
SELECT nombre, categoria, v, u, round(100.0 * u / nullif(v, 0), 2) AS u_por_100_visitas
FROM p WHERE v >= (SELECT percentile_cont(0.75) WITHIN GROUP (ORDER BY v) FROM p)
ORDER BY 5 ASC, v DESC LIMIT 8;
```

**Acción recomendada:** revisar primero los tres con peor tasa (Vestido Lite Nimbus, Peluche Smart Zenit, Telefono Smart Nimbus): precio frente a la categoría, stock y disponibilidad de talla o variante, fotos y descripción. Si la revisión no explica la brecha, bajar su posición en los listados para no gastar visitas en productos que no convierten. Repetir la consulta a las dos semanas para medir el cambio.

**Limitación:** la tasa depende del criterio "cuartil superior de visitas" y del periodo de 90 días; como es un ranking, con otro mes o filtro siempre lista productos aunque su tasa no sea baja (revisar la columna de tasa antes de actuar); un producto nuevo o estacional puede aparecer aquí sin ser un problema. La tabla no distingue si la falta de ventas viene de precio, stock o contenido: eso requiere datos que el almacén no tiene (inventario, historial de precios).

---

## Hallazgo 3. Cinco vendedores despachan en promedio 99 horas, más de cuatro veces el promedio del resto

**Pregunta del caso:** ¿qué vendedores despachan lento?

| Vendedor | Pedidos despachados | Horas promedio hasta despacho |
|---|---:|---:|
| Ramos, Polanco y Escobar | 114 | 114.4 |
| Club Sáenz-Yáñez | 154 | 112.7 |
| Industrias Montemayor y Figueroa | 229 | 102.1 |
| Proyectos Merino y Carrasco | 114 | 86.3 |
| Nevárez, Valdivia y Varela | 121 | 74.9 |

- Los cinco suman 732 de 7,421 pedidos despachados (9.9 %) con **99.3 h** de promedio; los otros 45 vendedores promedian **21.7 h**. El sexto más lento está en 36.7 h, de modo que hay una separación clara.
- El promedio general es 29.4 h; sin esos cinco bajaría a 21.7 h (7.7 h menos, 26 %).
- La mensajería no lo explica: el tiempo hasta el despacho es parecido en las cuatro (28.7 a 30.2 h). Lo que sí cambia con la mensajería es la entrega después del despacho: Correos Rapidos CR 72.3 h y TicoEnvios 54.3 h frente a Express GAM 23.7 h y Motoenvios Urbanos 15.0 h.

**Consulta** (tarjeta "Vendedores más lentos para despachar", sobre la vista materializada `dw.mv_despachos_mes`):

```sql
SELECT vendedor, sum(despachos) AS pedidos_despachados,
       round(sum(horas_despacho) / sum(despachos), 1) AS horas_promedio
FROM dw.mv_despachos_mes
GROUP BY vendedor_sk, vendedor
HAVING sum(despachos) >= 10
ORDER BY horas_promedio DESC LIMIT 7;
-- carrier: GROUP BY mensajeria con sum(horas_entrega) / sum(entregas)
```

**Acción recomendada:** fijar un acuerdo de despacho (por ejemplo 48 h) y notificar a los cinco vendedores con su cifra; si no mejoran en el siguiente corte, reducir su visibilidad en el listado o limitar los pedidos que reciben. Aparte, revisar con Correos Rapidos CR y TicoEnvios los tiempos de entrega, que son entre 2 y 5 veces los de las mensajerías de cobertura GAM.

**Limitación:** las horas se miden del pedido al despacho; no distinguen fines de semana, feriados ni falta de stock, que pueden explicar parte de la demora. Se exigen al menos 10 pedidos despachados por vendedor para evitar conclusiones con muestras mínimas. La comparación de mensajerías mezcla cobertura nacional y GAM, que no son directamente comparables. `mv_despachos_mes` es una vista materializada: refleja la última ejecución del DAG, no necesariamente el último pedido.

---

## Cómo reproducir

```bash
docker compose up -d --build                      # incluye metabase-init (dashboard)
docker compose run --rm quality && docker compose run --rm dw
docker compose exec airflow python -m dw.run cube
# Metabase: http://localhost:3030  (usuario y contraseña en el README)
```

Las consultas de esta hoja se pueden ejecutar tal cual con `docker compose exec -e PGPASSWORD=bi_lector_dev postgres psql -h 127.0.0.1 -U bi_lector -d dw`.
