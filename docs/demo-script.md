# Guion del video de demostración

Proyecto final ISW-623, Grupo 12, caso «Marketplace de comercio electrónico». Duración máxima: **10 minutos** (este guion suma 9:50, con 10 segundos de margen). Participan los dos integrantes:

- **Josué** (Josué David Solís Gamboa): presenta el caso, la arquitectura, NiFi, el modelo dimensional, Metabase y el cierre.
- **Bernal** (Bernal Santiago Vargas Solís): levanta el ambiente, calidad, Airflow, seguridad y respaldo.

La grabación la hace el equipo; este documento es solo el guion. Las cifras que aparecen abajo son las de la ejecución limpia documentada en [`docs/clean-run/`](clean-run/) y las de la [hoja de decisiones](decision-sheet.md); si el estado del ambiente cambia (por ejemplo el productor sigue generando eventos), pueden variar unas pocas unidades. Los datos son sintéticos.

## Antes de grabar (5 minutos, fuera del video)

1. Docker Desktop encendido y `docker info` sin error.
2. Ambiente cargado: `docker compose up -d --build`, esperar a que `docker compose ps` muestre todo `healthy`, y que el DAG `marketplace_pipeline` haya corrido (o ejecutar `bash scripts/clean_run.sh` una vez, que deja todo cargado).
3. Tener un respaldo reciente: `docker compose run --rm --build backup`.
4. Pestañas abiertas del navegador, en este orden: NiFi `http://localhost:8080/nifi`, MinIO `http://localhost:9001` (`minioadmin` / `minioadmin_dev`), Airflow `http://localhost:8081` (`admin` / `admin`), Metabase `http://localhost:3030` (`admin@marketplace.local` / `Marketplace2026!`).
5. Una terminal en la raíz del repositorio (Git Bash), con letra grande. Para el corte de la parte 2 conviene grabar el `up` ya hecho y mostrar solo `docker compose ps`; el tiempo real de arranque desde cero (medido en la ejecución limpia) se dice de palabra.
6. Pruebas de la grabación: dos tomas completas, verificar audio y que el texto de la terminal se lea.

## Línea de tiempo

| # | Tiempo | Quién | Segmento |
|---|---|---|---|
| 1 | 0:00 a 0:50 | Josué | Caso, equipo y arquitectura |
| 2 | 0:50 a 1:40 | Bernal | Ambiente con `docker compose` |
| 3 | 1:40 a 2:50 | Josué | NiFi y la zona raw en MinIO |
| 4 | 2:50 a 4:00 | Bernal | Calidad: curated, rejected y reporte |
| 5 | 4:00 a 5:10 | Josué | Esquema en estrella y cubo OLAP |
| 6 | 5:10 a 6:00 | Bernal | Airflow: el DAG |
| 7 | 6:00 a 7:30 | Josué | Dashboard de Metabase y hallazgos |
| 8 | 7:30 a 8:50 | Bernal | Seguridad, respaldo y prueba de manipulación |
| 9 | 8:50 a 9:40 | Josué | Benchmarks y matriz de selección |
| 10 | 9:40 a 9:50 | Ambos | Cierre |

## 1. Caso, equipo y arquitectura (0:00 a 0:50, Josué)

Pantalla: diagrama de arquitectura (`docs/report/img/arquitectura.svg`, abierto en el navegador o en el informe PDF).

Dice:
- «Somos el Grupo 12: Josué Solís y Bernal Vargas. El caso es un marketplace de comercio electrónico y las tres preguntas del negocio son: dónde se cae el embudo de conversión, qué productos tienen muchas visitas y pocas ventas, y qué vendedores despachan lento.»
- «Cuatro fuentes: PostgreSQL (pedidos), MongoDB (catálogo y reseñas), un CSV de envíos y Kafka con el clickstream. NiFi las lleva a un data lake en MinIO, una etapa de calidad separa curated de rejected, se carga una estrella en PostgreSQL, Airflow orquesta y Metabase muestra el resultado.»

## 2. Ambiente con `docker compose` (0:50 a 1:40, Bernal)

Comandos:

```bash
docker compose ps
```

Dice:
- «Todo el ambiente se levanta con un solo comando, `docker compose up -d --build`. En la prueba de ejecución limpia, partiendo de `docker compose down -v`, los servicios quedaron saludables en unos 40 segundos con las imágenes ya construidas.» (usar el tiempo exacto de `docs/clean-run/`.)
- Señalar en `docker compose ps`: postgres, mongo, kafka, minio, nifi, airflow y metabase en `healthy`; `producer` generando eventos en vivo.
- «Los contenedores de un solo uso (`nifi-init`, `security-init`, `metabase-init`) dejan NiFi, los roles y el dashboard configurados sin clics.»

## 3. NiFi y la zona raw (1:40 a 2:50, Josué)

Pantalla: `http://localhost:8080/nifi`, grupo `ingest-to-raw` con sus cuatro grupos hijos; luego MinIO, bucket `datalake`, carpeta `raw/`.

Dice:
- «Un grupo por fuente. PostgreSQL se extrae de forma incremental por `updated_at` cada 30 segundos; MongoDB como snapshot diario; el CSV con `ListFile` y `FetchFile`; Kafka en micro-lotes de 500 eventos o 60 segundos.»
- Mostrar en MinIO la ruta `raw/postgres/pedidos/fecha=2026-.../` y abrir un objeto: JSON Lines.
- «La convención de ruta es fuente, entidad y fecha de ingesta en formato ISO; el formato dd/mm/aaaa solo se usa para lectura humana (decisión D-07).»

Opcional, si hay tiempo: `docker compose exec postgres psql -U marketplace -d marketplace -c "update pedidos set updated_at = now() at time zone 'utc' where id = 1"` y mostrar que aparece un objeto pequeño nuevo en menos de 30 segundos.

## 4. Calidad (2:50 a 4:00, Bernal)

Comandos:

```bash
docker compose run --rm quality
```

Pantalla: salida de la ejecución y MinIO (`curated/pedidos/fecha=.../part-0000.parquet`, `rejected/pedidos/...`, `reports/quality/`).

Dice:
- «Once reglas documentadas en `docs/quality-rules.md`: rechazan, corrigen o marcan. Por ejemplo R02 rechaza pedidos con monto menor o igual a cero y R03 las reseñas con puntaje fuera de 1 a 5.»
- Mostrar las cifras del resumen: pedidos 7,995 aceptados y 5 rechazados; reseñas 2,990 aceptadas y 10 rechazadas (cifras de la ejecución con la semilla por defecto).
- Abrir un objeto de `rejected/` en la consola de MinIO o describir sus columnas `rule_id`, `motivo` y `raw_object`.
- «Es idempotente: correrla dos veces da los mismos objetos (mismo ETag).»

## 5. Esquema en estrella y cubo OLAP (4:00 a 5:10, Josué)

Comandos:

```bash
docker compose exec postgres psql -U dw -d dw -c "\dt dw.*"
docker compose exec postgres psql -U dw -d dw -c "select nivel_tiempo, nivel_categoria, monto, unidades from dw.v_cubo_ventas_rollup where nivel_tiempo = 'total' and nivel_categoria = 'total'"
docker compose exec postgres psql -U dw -d dw -c "select * from dw.v_cubo_embudo_cube where nivel = 'canal'"
docker compose exec postgres psql -U dw -d dw -c "select * from dw.v_despachos_rollup where nivel = 'total'"
```

Pantalla: el diagrama de la estrella de `docs/dw-model.md` (o la sección «Modelo dimensional» del informe).

Dice:
- «Dos hechos con granos distintos: actividad por día, producto, vendedor y canal; y despachos, uno por pedido despachado. Cinco dimensiones con clave sustituta y miembro desconocido -1. No hay datos personales del comprador en el almacén.»
- «El cubo son vistas con `ROLLUP` y `CUBE` más una vista materializada para los despachos; las filas de subtotal se identifican con `GROUPING()`.»
- Mostrar el total de monto del `ROLLUP` y decir que coincide con el de la tabla de hechos (la validación compara 21 controles contra curated).

## 6. Airflow (5:10 a 6:00, Bernal)

Pantalla: `http://localhost:8081`, DAG `marketplace_pipeline`, pestaña Graph.

Comandos (alternativa al botón):

```bash
docker compose exec airflow airflow dags trigger marketplace_pipeline
docker compose exec airflow airflow dags list-runs -d marketplace_pipeline
```

Dice:
- «El DAG encadena cinco tareas: calidad, dimensiones, hechos, validación y refresco del cubo. Si la validación falla, el cubo no se refresca.»
- Disparar el DAG y mostrar las tareas en verde. Mencionar `@daily`, sin catch-up, un run a la vez.

## 7. Dashboard de Metabase (6:00 a 7:30, Josué)

Pantalla: `http://localhost:3030`, colección «Marketplace Grupo 12», dashboard «Marketplace: decisiones comerciales».

Dice y muestra, en este orden:
1. Embudo: «el 4.30 % de las visitas llega a compra y se pierde el 75.2 % entre visita y carrito.» Aplicar el filtro **Canal** y mostrar que el patrón es igual en `web` y `app`.
2. Productos con muchas visitas y pocas ventas: «ocho productos del cuartil superior de visitas venden 0.42 unidades por 100 visitas contra 20.18 del catálogo.» Aplicar el filtro **Categoría** (por ejemplo Electrónica) y luego el filtro **Mes**.
3. Vendedores lentos: «cinco vendedores promedian 99.3 horas hasta el despacho contra 21.7 del resto; la mensajería no lo explica.» Aplicar el filtro **Mensajería**.
4. Cerrar con la acción recomendada de cada hallazgo (están en `docs/decision-sheet.md`) y decir que el dashboard se crea solo en `up` y que está exportado en `metabase/export/dashboard-export.json`.

## 8. Seguridad, respaldo y manipulación (7:30 a 8:50, Bernal)

Comandos:

```bash
# roles y enmascaramiento
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select * from seguridad.v_compradores_enmascarado limit 3"
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select correo from public.compradores limit 1"
docker compose exec -e PGPASSWORD=bi_lector_dev postgres psql -h 127.0.0.1 -U bi_lector -d dw -c "delete from dw.fact_despachos"

# restauración con verificación y prueba de manipulación
docker compose run --rm restore
docker compose run --rm --entrypoint python restore -m security.tamper
docker compose run --rm restore
docker compose run --rm --entrypoint python restore -m security.tamper --undo

# retención (simulada)
docker compose run --rm retention --today 2027-03-15
```

Dice:
- «Mínimo privilegio: el rol `soporte` solo ve vistas enmascaradas y recibe `permission denied` al leer la tabla base; Metabase usa `bi_lector`, de solo lectura, y un `DELETE` es rechazado.»
- «En el clickstream y en curated el comprador se reemplaza por un HMAC-SHA256 con clave; nombre, correo y dirección no llegan a curated ni al almacén. Esto responde a la Ley 8968 de protección de datos personales; la clasificación campo por campo está en `docs/security.md`.»
- «El respaldo guarda `pg_dump` y `mongodump` en MinIO con un manifiesto SHA-256. La restauración verifica el hash antes de tocar nada y restaura a bases `_restore`.» Mostrar el conteo de filas comparado.
- Manipulación: después de `security.tamper`, la restauración imprime `CHECKSUM MISMATCH` y termina con código 2 sin crear ninguna base. Deshacer con `--undo`.
- Retención: raw 365 días, rejected 90, reportes 180 y respaldos 30 (siempre se conserva el último); la ejecución en seco muestra qué se borraría.

## 9. Benchmarks y matriz de selección (8:50 a 9:40, Josué)

Pantalla: `docs/dbms-selection.md` (sección «Selected engine per role») y `docs/benchmarks/results.md`.

Dice:
- «Medimos nosotros mismos PostgreSQL contra MongoDB con los mismos datos, Kafka y MinIO, con calentamiento, siete repeticiones, mediana y p95. Los resultados están versionados.»
- «La matriz ponderada elige PostgreSQL para OLTP y almacén (4.70), Kafka para eventos (4.65) y MinIO para el lago (3.95). Para el catálogo, la matriz da 4.35 a PostgreSQL con JSONB frente a 4.00 de MongoDB; lo reportamos tal cual. Mantenemos MongoDB porque el caso exige una fuente documental y es la fuente que NiFi extrae (decisión D-47).»

## 10. Cierre (9:40 a 9:50, ambos)

- Josué: «Todo se levanta desde cero con `docker compose up -d --build` y la prueba de ejecución limpia corre las ocho suites de pruebas.»
- Bernal: «El código, el informe técnico y la documentación de decisiones están en el repositorio. Gracias.»

## Lista de verificación antes de entregar el video

- [ ] Duración total de 10:00 o menos.
- [ ] Hablan los dos integrantes.
- [ ] Se ve `docker compose` levantando o mostrando el ambiente.
- [ ] Se ven NiFi, MinIO (zonas raw, curated, rejected), el reporte de calidad, la estrella y el cubo, el DAG de Airflow y el dashboard con filtros.
- [ ] Se ven roles, enmascaramiento, respaldo y la prueba de manipulación del respaldo.
- [ ] Se muestra la matriz de selección y la decisión D-47.
- [ ] No aparecen contraseñas reales (todas las que se ven son valores de desarrollo de `env.example`).
