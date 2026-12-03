# Guion del video de demostración

Proyecto final ISW-623, Grupo 12, caso «Marketplace de comercio electrónico». Duración máxima: **10 minutos** (este guion suma 9:50, con 10 segundos de margen). Participan los dos integrantes:

- **Josué** (Josué David Solís Gamboa): presenta el caso, la arquitectura, NiFi, el modelo dimensional, Metabase y el cierre.
- **Bernal** (Bernal Santiago Vargas Solís): ambiente, calidad, Airflow, seguridad y respaldo.

El ambiente **ya está montado y cargado**: no hay que levantar nada ni esperar cargas durante la grabación. Cada segmento trae los comandos exactos para copiar y pegar, cuánto tardan y qué hay que señalar en pantalla. Todos los comandos se probaron el 03/12/2026 sobre este mismo ambiente, y las cifras de abajo son las que dieron. Los datos son sintéticos.

## Estado del ambiente (ya preparado)

| Pieza | Estado |
|---|---|
| Contenedores | 9 servicios arriba y `healthy` (postgres, mongo, kafka, minio, nifi, airflow, metabase, producer, pc3_pg) |
| Data lake | `raw/`, `curated/`, `rejected/` y `reports/` con datos en el bucket `datalake` |
| Almacén | `dw.fact_actividad_producto` 47,388 filas, `dw.fact_despachos` 7,421, `dw.mv_despachos_mes` 600 |
| Airflow | DAG `marketplace_pipeline` con corridas en `success` |
| Metabase | Dashboard «Marketplace: decisiones comerciales» creado con sus filtros |
| Respaldo | Respaldo verificado `20261203T213429Z` en `datalake/backups/` (lo usa el segmento 8) |
| Imágenes | `quality`, `restore`, `retention` y `dw` ya construidas: los `run` arrancan en segundos |

Si Docker Desktop se cerró o la PC se reinició, los volúmenes se conservan. Basta con esto (unos 60 segundos, sin reconstruir ni recargar):

```bash
docker compose up -d
docker compose ps
```

**No ejecutar** `docker compose down -v` ni `bash scripts/clean_run.sh` antes de grabar: los dos borran los volúmenes, y recargar todo tarda unos 6 minutos.

## Antes de grabar (2 minutos, fuera del video)

1. Terminal Git Bash en la raíz del repositorio, con letra grande. Verificación rápida (unos 10 segundos), todo debe salir `healthy` y `{"status":"ok"}`:

   ```bash
   docker compose ps --format '{{.Service}}: {{.Status}}'
   curl -s localhost:3030/api/health
   ```

2. Pestañas del navegador abiertas, con la sesión ya iniciada, en este orden:
   1. Diagrama: `docs/report/img/arquitectura.svg`
   2. NiFi: `http://localhost:8080/nifi`
   3. MinIO: `http://localhost:9001` (`minioadmin` / `minioadmin_dev`), ya dentro del bucket `datalake`
   4. Airflow: `http://localhost:8081` (`admin` / `admin`), ya en el DAG `marketplace_pipeline`, pestaña Graph
   5. Metabase: `http://localhost:3030` (`admin@marketplace.local` / `Marketplace2026!`), ya en el dashboard
   6. `docs/dbms-selection.md` y `docs/benchmarks/results.md`, abiertos en GitHub o en el editor
3. Tener este guion abierto en otra pantalla para copiar los comandos.

## Línea de tiempo

| # | Tiempo | Quién | Segmento | Comandos |
|---|---|---|---|---|
| 1 | 0:00 a 0:50 | Josué | Caso, equipo y arquitectura | ninguno |
| 2 | 0:50 a 1:40 | Bernal | Ambiente con `docker compose` | 1 (instantáneo) |
| 3 | 1:40 a 2:50 | Josué | NiFi y la zona raw en MinIO | 0, o 1 opcional |
| 4 | 2:50 a 4:00 | Bernal | Calidad: curated, rejected y reporte | 1 (unos 15 s) |
| 5 | 4:00 a 5:10 | Josué | Esquema en estrella y cubo OLAP | 4 (instantáneos) |
| 6 | 5:10 a 6:00 | Bernal | Airflow: el DAG | botón, o 1 comando (unos 20 s) |
| 7 | 6:00 a 7:30 | Josué | Dashboard de Metabase y hallazgos | ninguno |
| 8 | 7:30 a 8:50 | Bernal | Seguridad, respaldo y prueba de manipulación | 8 (cada uno menos de 10 s) |
| 9 | 8:50 a 9:40 | Josué | Benchmarks y matriz de selección | ninguno |
| 10 | 9:40 a 9:50 | Ambos | Cierre | ninguno |

## 1. Caso, equipo y arquitectura (0:00 a 0:50, Josué)

**Pantalla:** el diagrama `docs/report/img/arquitectura.svg`.

**Dice:**
- «Somos el Grupo 12: Josué Solís y Bernal Vargas. El caso es un marketplace de comercio electrónico y las tres preguntas del negocio son: dónde se cae el embudo de conversión, qué productos tienen muchas visitas y pocas ventas, y qué vendedores despachan lento.»
- «Cuatro fuentes: PostgreSQL (pedidos), MongoDB (catálogo y reseñas), un CSV de envíos y Kafka con el clickstream. NiFi las lleva a un data lake en MinIO, una etapa de calidad separa curated de rejected, se carga una estrella en PostgreSQL, Airflow orquesta y Metabase muestra el resultado.»

## 2. Ambiente con `docker compose` (0:50 a 1:40, Bernal)

**Comando:**

```bash
docker compose ps
```

**Mostrar:** postgres, mongo, kafka, minio, nifi, airflow y metabase en `healthy`, y `producer` generando eventos en vivo.

**Dice:**
- «Todo el ambiente se levanta con un solo comando, `docker compose up -d --build`. En la prueba de ejecución limpia, partiendo de cero con `docker compose down -v`, el ambiente completo con los datos cargados y las ocho suites de pruebas tardó 6 minutos 18 segundos.»
- «Los contenedores de un solo uso (`nifi-init`, `security-init`, `metabase-init`) dejan configurados NiFi, los roles y el dashboard sin un solo clic.»

## 3. NiFi y la zona raw (1:40 a 2:50, Josué)

**Pantalla:** NiFi, grupo `ingest-to-raw` con sus cuatro grupos hijos; después MinIO, bucket `datalake`, carpeta `raw/`.

**Mostrar:**
1. En NiFi, entrar a `ingest-to-raw` y señalar los cuatro grupos (uno por fuente).
2. En MinIO, entrar a `raw/postgres/pedidos/fecha=2026-12-02/` y abrir un objeto: es JSON Lines.

**Dice:**
- «Un grupo por fuente. PostgreSQL se extrae de forma incremental por `updated_at` cada 30 segundos, MongoDB como snapshot diario, el CSV con `ListFile` y `FetchFile` y Kafka en micro-lotes de 500 eventos o 60 segundos.»
- «La convención de ruta es fuente, entidad y fecha de ingesta en formato ISO. El formato dd/mm/aaaa solo se usa para lectura humana (decisión D-07).»

**Opcional, solo si sobra tiempo:** el comando de abajo actualiza un pedido. En menos de 30 segundos aparece un objeto nuevo y pequeño en `raw/postgres/pedidos/` (con la fecha de hoy).

```bash
docker compose exec postgres psql -U marketplace -d marketplace -c "update pedidos set updated_at = now() at time zone 'utc' where id = 1"
```

## 4. Calidad (2:50 a 4:00, Bernal)

**Comando (unos 15 segundos):**

```bash
docker compose run --rm quality
```

**Mostrar:**
1. La tabla por entidad: **pedidos 7,995 aceptados y 5 rechazados**, **reseñas 2,990 aceptadas y 10 rechazadas**, **clickstream 140,077 aceptados y 14,812 rechazados**.
2. La tabla de reglas al final: R01 descarta eventos duplicados de Kafka, R02 rechaza montos menores o iguales a cero y R03 los puntajes fuera de 1 a 5.
3. En MinIO: `curated/pedidos/fecha=.../part-0000.parquet`, una carpeta de `rejected/` (cada fila trae las columnas `rule_id`, `motivo` y `raw_object`) y `reports/quality/fecha=2026-12-03/quality_report.json`.

**Dice:**
- «Once reglas documentadas en `docs/quality-rules.md`: unas rechazan, otras corrigen y otras marcan.»
- «Los rechazos del clickstream son eventos duplicados: Kafka entrega al menos una vez, y la regla R01 conserva solo la primera aparición.»
- «Es idempotente: si la corremos dos veces, quedan los mismos objetos con el mismo ETag.»

## 5. Esquema en estrella y cubo OLAP (4:00 a 5:10, Josué)

**Pantalla:** el diagrama de la estrella en `docs/dw-model.md` y, después, la terminal.

**Comandos (instantáneos), uno por uno:**

```bash
docker compose exec postgres psql -U dw -d dw -c "\dt dw.*"
```

```bash
docker compose exec postgres psql -U dw -d dw -c "select nivel_tiempo, nivel_categoria, monto, unidades from dw.v_cubo_ventas_rollup where nivel_tiempo = 'total' and nivel_categoria = 'total'"
```

```bash
docker compose exec postgres psql -U dw -d dw -c "select * from dw.v_cubo_embudo_cube where nivel = 'canal'"
```

```bash
docker compose exec postgres psql -U dw -d dw -c "select * from dw.v_despachos_rollup where nivel = 'total'"
```

**Mostrar:**
- El gran total del `ROLLUP`: monto **₡1,344,209,900.00** y **15,386 unidades**.
- El embudo del `CUBE` por canal: web con 50,072 visitas y app con 40,680, y una conversión casi igual (4.17 % y 4.07 %).
- El total de despachos: **7,421 despachos** con **29.36 h** de promedio hasta el despacho.

**Dice:**
- «Dos hechos con granos distintos: la actividad por día, producto, vendedor y canal, y los despachos, uno por cada pedido despachado. Cinco dimensiones con clave sustituta y un miembro desconocido -1. El almacén no tiene datos personales del comprador.»
- «El cubo son vistas con `ROLLUP` y `CUBE` más una vista materializada para los despachos. Las filas de subtotal se identifican con `GROUPING()`.»
- «El total del `ROLLUP` coincide con el de la tabla de hechos: la validación compara 21 controles contra curated.»

## 6. Airflow (5:10 a 6:00, Bernal)

**Pantalla:** Airflow, DAG `marketplace_pipeline`, pestaña Graph.

**Mostrar:** disparar el DAG con el botón ▶ (Trigger DAG). La corrida tarda unos 20 segundos y las cinco tareas se van poniendo en verde. Si se prefiere la terminal:

```bash
docker compose exec airflow airflow dags trigger marketplace_pipeline
docker compose exec airflow airflow dags list-runs -d marketplace_pipeline
```

**Dice:**
- «El DAG encadena cinco tareas: calidad, dimensiones, hechos, validación y refresco del cubo. Si la validación falla, el cubo no se refresca.»
- «Corre `@daily`, sin catch-up y con un solo run a la vez.»

## 7. Dashboard de Metabase (6:00 a 7:30, Josué)

**Pantalla:** Metabase, colección «Marketplace Grupo 12», dashboard «Marketplace: decisiones comerciales».

**Mostrar y decir, en este orden:**
1. **Embudo:** «De 90,752 visitas, 3,742 terminan en compra: una conversión del 4.12 %. La mayor caída está entre visita y carrito, donde se pierde el 75.7 %.» Aplicar el filtro **Canal** y mostrar que el patrón se repite en `web` y en `app`.
2. **Productos con muchas visitas y pocas ventas:** «Ocho productos del cuartil superior de visitas suman 9,047 visitas y venden solo 32 unidades: 0.35 unidades por cada 100 visitas, contra 16.95 del catálogo completo.» Aplicar el filtro **Categoría** (por ejemplo Electrónica) y después el filtro **Mes**.
3. **Vendedores lentos:** «Cinco vendedores promedian 99.3 horas hasta el despacho, contra 21.7 del resto, y la mensajería no lo explica.» Aplicar el filtro **Mensajería**.
4. **Cierre:** decir la acción recomendada de cada hallazgo (están en `docs/decision-sheet.md`). Mencionar que el dashboard se crea solo al hacer `up` y que está exportado en `metabase/export/dashboard-export.json`.

## 8. Seguridad, respaldo y manipulación (7:30 a 8:50, Bernal)

**Comandos, en este orden (cada uno tarda menos de 10 segundos):**

Roles y enmascaramiento:

```bash
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select * from seguridad.v_compradores_enmascarado limit 3"
```

```bash
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select correo from public.compradores limit 1"
```

```bash
docker compose exec -e PGPASSWORD=bi_lector_dev postgres psql -h 127.0.0.1 -U bi_lector -d dw -c "delete from dw.fact_despachos"
```

Restauración verificada y prueba de manipulación:

```bash
docker compose run --rm restore
```

```bash
docker compose run --rm --entrypoint python restore -m security.tamper
```

```bash
docker compose run --rm restore
```

```bash
docker compose run --rm --entrypoint python restore -m security.tamper --undo
```

Retención (simulada, no borra nada):

```bash
docker compose run --rm retention --today 2027-03-15
```

**Qué se ve en cada uno:**

| Comando | Resultado esperado |
|---|---|
| Vista enmascarada | Nombres como `C*** U***` y correos como `c***@example.com` |
| Tabla base como `soporte` | `ERROR: permission denied for schema public` (es lo esperado) |
| `DELETE` como `bi_lector` | `ERROR: permission denied for table fact_despachos` (es lo esperado) |
| Primer `restore` | Tres artefactos con «OK (counts match the manifest)»: 29,546 filas de `marketplace`, 56,062 de `dw` y 3,500 documentos de Mongo; termina con `RESULT: restore verified` |
| `security.tamper` | «flipped one byte of ... dw.dump» |
| Segundo `restore` | `CHECKSUM MISMATCH, nothing was restored` con los dos hashes; sale con código 2 y no crea ninguna base |
| `--undo` | «restored the original ... dw.dump»: el respaldo queda como antes |
| Retención | Tabla por zona: raw 365 días, rejected 90, reports 180 y backups 30 (siempre conserva el último) |

**Dice:**
- «Mínimo privilegio: el rol `soporte` solo ve vistas enmascaradas y recibe `permission denied` si intenta leer la tabla base. Metabase usa `bi_lector`, que es de solo lectura, y por eso el `DELETE` se rechaza.»
- «En el clickstream y en curated, el comprador se reemplaza por un HMAC-SHA256 con clave. El nombre, el correo y la dirección no llegan ni a curated ni al almacén. Esto responde a la Ley 8968 de protección de datos personales, y la clasificación campo por campo está en `docs/security.md`.»
- «El respaldo guarda `pg_dump` y `mongodump` en MinIO con un manifiesto SHA-256. La restauración verifica el hash antes de tocar nada y restaura en bases `_restore`.»
- «Si alteramos un solo byte del respaldo, la restauración lo detecta y no restaura nada.»

**Importante:** no saltarse el `--undo`. Si se olvida, el siguiente `restore` seguirá fallando. Para dejarlo igual que antes basta con correr el `--undo` cuando sea.

## 9. Benchmarks y matriz de selección (8:50 a 9:40, Josué)

**Pantalla:** `docs/dbms-selection.md` (sección «Selected engine per role») y `docs/benchmarks/results.md`.

**Dice:**
- «Comparamos nosotros mismos PostgreSQL contra MongoDB con los mismos datos, y también medimos Kafka y MinIO, con calentamiento, siete repeticiones, mediana y p95. Los resultados están versionados.»
- «La matriz ponderada elige PostgreSQL para OLTP y para el almacén (4.70), Kafka para eventos (4.65) y MinIO para el lago (3.95). Para el catálogo, la matriz le da 4.35 a PostgreSQL con JSONB frente a 4.00 de MongoDB, y lo reportamos tal cual. Mantenemos MongoDB porque el caso exige una fuente documental y es la fuente que NiFi extrae (decisión D-47).»

## 10. Cierre (9:40 a 9:50, ambos)

- Josué: «Todo se levanta desde cero con `docker compose up -d --build`, y la prueba de ejecución limpia corre las ocho suites de pruebas.»
- Bernal: «El código, el informe técnico y la documentación de decisiones están en el repositorio. Gracias.»

## Lista de verificación antes de entregar el video

- [ ] Duración total de 10:00 o menos.
- [ ] Hablan los dos integrantes.
- [ ] Se ve `docker compose` mostrando el ambiente.
- [ ] Se ven NiFi, MinIO (zonas raw, curated y rejected), el reporte de calidad, la estrella y el cubo, el DAG de Airflow y el dashboard con filtros.
- [ ] Se ven los roles, el enmascaramiento, el respaldo y la prueba de manipulación del respaldo.
- [ ] Se muestran la matriz de selección y la decisión D-47.
- [ ] No aparecen contraseñas reales: todas las que se ven son valores de desarrollo de `env.example`.
- [ ] Se corrió el `--undo` de la prueba de manipulación.
