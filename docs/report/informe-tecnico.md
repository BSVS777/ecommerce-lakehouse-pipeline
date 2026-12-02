---
title: "Plataforma de datos para un marketplace de comercio electrónico"
subtitle: "Informe técnico del proyecto final de ISW-623 Bases de Datos Avanzadas, Grupo 12"
author: "Josué David Solís Gamboa (208540405) y Bernal Santiago Vargas Solís (208690460)"
date: "02/12/2026"
lang: es
---

# Resumen

Este informe describe la plataforma de datos construida para el caso «Marketplace de comercio electrónico»: cuatro fuentes heterogéneas (PostgreSQL, MongoDB, un archivo CSV y un flujo de eventos en Kafka) se integran con Apache NiFi en un data lake sobre MinIO, una etapa de calidad con 11 reglas separa los datos aceptados de los rechazados, un esquema en estrella en PostgreSQL con un cubo OLAP responde las preguntas del negocio, Apache Airflow orquesta el proceso y Metabase muestra el resultado en un dashboard. La seguridad (roles de mínimo privilegio, enmascaramiento, seudonimización, respaldo con SHA-256 y retención) se diseñó con la Ley N.º 8968 como referencia.

Todo el ambiente se levanta desde cero con `docker compose up -d --build`. Los datos son **sintéticos**: los genera un programa con semilla fija (417230865, la suma de las dos cédulas del grupo), por lo que no son ventas reales y cualquier cifra de este informe describe el conjunto generado.

El código, la documentación y las decisiones de diseño (D-01 a D-49) están en el repositorio `ecommerce-lakehouse-pipeline`; este informe cita los identificadores de decisión y los documentos donde se amplía cada tema.

# 1. Caso de estudio

El marketplace conecta vendedores y compradores. La gerencia necesita responder tres preguntas con datos:

1. **Embudo de conversión:** ¿en qué etapa (visita, carrito, checkout, compra) se pierde la mayor parte de los visitantes?
2. **Productos con muchas visitas y pocas ventas:** ¿cuáles reciben tráfico pero no se venden?
3. **Vendedores lentos:** ¿qué vendedores tardan más en despachar un pedido?

Las fuentes, todas generadas con la misma semilla (`generators/`):

| Fuente | Contenido | Volumen |
|----|------|--------|
| PostgreSQL `marketplace` (OLTP) | `categorias`, `vendedores`, `compradores`, `productos`, `pedidos`, `detalle_pedido`, `pagos` | 10, 50, 2,000, 500, 8,000, 10,986 y 8,000 filas |
| MongoDB `marketplace` | `catalogo` (atributos variables por categoría) y `resenas` | 500 y 3,000 documentos |
| Archivos CSV | `envios.csv` y `mensajerias.csv` | 7,432 y 4 filas |
| Kafka `clickstream` | eventos `view`, `add_to_cart`, `checkout`, `purchase` | unos 115,000 eventos de respaldo (90 días) y eventos en vivo (2 por segundo) |

El periodo de actividad cubre del 01/09/2026 al 29/11/2026. Los generadores inyectan a propósito registros sucios para ejercitar las reglas de calidad: 5 pedidos con monto menor o igual a cero, 20 valores de canal con formato no canónico, 10 correos inválidos, 6 reseñas con puntaje fuera de rango, 4 reseñas de productos inexistentes, 6 envíos entregados antes de despacharse y 50 eventos duplicados. Los pagos guardan solo el método y el estado: nunca se almacenan datos de tarjeta.

# 2. Arquitectura

![Arquitectura de la plataforma](img/arquitectura.svg)

El flujo completo es: fuentes, NiFi, zona `raw` del lago, etapa de calidad, zonas `curated` y `rejected`, base `dw` (estrella y cubo), Metabase. Airflow ejecuta el tramo posterior a la ingesta (calidad, dimensiones, hechos, validación y cubo). La seguridad atraviesa todas las capas.

| Componente | Versión | Rol | Puerto en el equipo |
|-----|----|--------|---|
| Apache NiFi | 1.28.1 | ingesta de las cuatro fuentes hacia `raw` | 8080 |
| MinIO | 2025.4.22 (imagen congelada, D-02) | data lake con API S3, bucket `datalake` | 9000 y 9001 |
| PostgreSQL | 16 | base OLTP `marketplace`, almacén `dw`, metadatos de Airflow y Metabase | 5432 |
| MongoDB | 7 | catálogo y reseñas | 27017 |
| Apache Kafka | 3.8.1 (modo KRaft, sin ZooKeeper) | clickstream | 9094 |
| Apache Airflow | 2.10.5 | orquestación del DAG `marketplace_pipeline` | 8081 |
| Metabase | 0.50.26 | dashboard | 3030 |
| Python (pandas, pyarrow, boto3, psycopg2) | 3.12 | generadores, calidad, carga del almacén, seguridad, benchmarks | sin puerto |

**Zonas del lago.** La convención de ruta es `s3://datalake/<zona>/<fuente>/<entidad>/fecha=AAAA-MM-DD/` (D-08). `raw` guarda copias fieles en JSON Lines con la fecha de ingesta; `curated` guarda Parquet particionado por la fecha del negocio (D-16); `rejected` guarda las filas rechazadas con su motivo (D-17); `reports` guarda los reportes de calidad y validación; `backups` guarda los respaldos. Las rutas usan fechas ISO y el formato dd/mm/aaaa se reserva para la lectura humana (D-07), porque la barra de una fecha dd/mm/aaaa crearía carpetas anidadas en un almacenamiento de objetos.

**Ingesta.** Un grupo de procesos de NiFi por fuente: PostgreSQL de forma incremental por `updated_at` cada 30 segundos (D-10), MongoDB como copia diaria completa (D-11), CSV con `ListFile` y `FetchFile`, y Kafka en micro-lotes de 500 eventos o 60 segundos (D-12). El flujo está versionado como `nifi/flows/ingest-to-raw.json` y un contenedor de un solo uso, `nifi-init`, lo despliega y lo arranca sin intervención manual (D-13).

**Orquestación.** El DAG `marketplace_pipeline` (diario, sin recuperación de fechas pasadas, una ejecución a la vez) encadena cinco tareas: `run_quality`, `load_dimensions`, `load_facts`, `validate_warehouse` y `refresh_cube`. Si la validación falla, la tarea falla sin reintentos y el cubo no se refresca (D-26).

# 3. Decisiones de diseño

El registro completo está en `docs/decisions.md` (49 decisiones con fecha, motivo e impacto). Las que más condicionan el resultado:

| Decisión | Qué se decidió y por qué |
|--|----------|
| D-03, D-04 | Metabase se publica en el puerto 3030 porque el 3000 estaba ocupado en el equipo de desarrollo; Docker Desktop debe estar encendido antes de ejecutar `docker compose`. |
| D-05 | NiFi 1.x por HTTP: NiFi 2.x obliga a HTTPS con credenciales generadas, lo que complica un arranque desde cero. Límite: la interfaz de NiFi no tiene autenticación. |
| D-06 | Una sola instancia de PostgreSQL con cuatro bases de datos: baja el consumo de RAM (el ambiente completo usa unos 4.5 GB) a cambio de compartir servidor entre la fuente y el almacén. |
| D-07, D-08, D-09 | Fechas ISO en rutas y almacenamiento; JSON Lines como formato único de `raw`; partición por fecha de ingesta en `raw`. |
| D-15 | La calidad reconstruye cada entidad desde todo `raw`: el resultado es una función pura de `raw` y correr dos veces da objetos idénticos (mismo ETag). Costo: crece con el tamaño de `raw`. |
| D-18 | Los hijos de un pedido rechazado (líneas, pagos, envíos) también se rechazan, para que curated no tenga huérfanos. |
| D-20 | Dos tablas de hechos con granos distintos: actividad por producto y despachos por pedido. Un despacho es un evento del pedido; a grano de producto repetiría las horas de los pedidos con varios productos. |
| D-21, D-32 | Privacidad por diseño: el almacén no contiene datos personales del comprador y en curated el comprador es un HMAC-SHA256 con clave. |
| D-22, D-23 | Miembro desconocido (clave -1) en lugar de descartar o fallar; dimensiones tipo 1 con upsert y hechos recargados completos en una transacción (idempotente). |
| D-26, D-27 | Un DAG diario que llama directamente a las funciones del pipeline; cubo con vistas para `ROLLUP` y `CUBE` y una vista materializada para los despachos. |
| D-30, D-31 | Roles de mínimo privilegio aplicados por `security-init` (idempotente); NiFi se conecta con un rol de solo lectura. |
| D-33, D-34 | Respaldo con manifiesto SHA-256 verificado antes de restaurar; retención por zona con ejecución en seco por defecto. |
| D-37 a D-41 | Metabase se aprovisiona por API al hacer `up`, con definiciones versionadas; el filtro es una variable de texto opcional en cada consulta. |
| D-42 a D-47 | Harness de benchmarks aislado, reglas de comparación justa, matriz ponderada como dato versionado y resultado del catálogo reportado tal cual (sección 7). |
| D-48, D-49 | Informe en Markdown con PDF generado dentro de Docker (sección 12) y script de ejecución limpia (sección 11). |

# 4. Reglas de calidad y resultados

La etapa de calidad (`quality/`) lee todos los objetos de `raw`, aplica las reglas y escribe `curated/` (Parquet por fecha del negocio), `rejected/` (con las columnas `rule_id`, `motivo` y `raw_object`) y un reporte JSON en `reports/quality/`. Una regla puede **rechazar** la fila, **corregirla** o **marcarla**. Cada regla es una función en `quality/rules.py` y se agrega con un decorador (guía en `docs/quality-rules.md`).

| Id | Entidad | Acción | Condición | Filas afectadas |
|-|---|--|--------|--:|
| R01 | clickstream | rechazar | `event_id` ya recibido (Kafka entrega al menos una vez); se conserva la primera aparición | 50 |
| R02 | pedidos | rechazar | `monto <= 0` | 5 |
| R03 | reseñas | rechazar | `puntaje` fuera del rango 1 a 5 | 6 |
| R04 | envíos | rechazar | `fecha_entrega` anterior a `fecha_despacho` | 6 |
| R05 | pedidos, clickstream | corregir | `canal` con espacios o mayúsculas (`"WEB "`) se normaliza a `web` o `app` | 20 |
| R06 | compradores | marcar | `correo` con formato inválido: la fila se conserva con `flag_correo_invalido` | 10 |
| R07 | reseñas | rechazar | `producto_id` inexistente en `productos` | 4 |
| R08 | todas menos clickstream | consolidar | varias versiones de la misma clave: se conserva la más reciente | 1 |
| R09 | detalle_pedido, pagos, envíos | rechazar | `pedido_id` de un pedido rechazado o inexistente (hijos de un padre rechazado, D-18) | 17 (7 + 5 + 5) |
| R10 | pedidos, reseñas, envíos, clickstream | rechazar | campo obligatorio vacío o no interpretable | 0 |
| R11 | pedidos, clickstream | rechazar | `canal` distinto de `web` o `app` tras normalizar | 0 |

Resultado del reporte de calidad de la ejecución limpia del 02/12/2026 (`reports/quality/fecha=2026-12-02/quality_report.json`), con la semilla del grupo y el ruido inyectado por defecto:

| Entidad | Filas leídas | Aceptadas | Rechazadas | Corregidas | Marcadas |
|------|--:|--:|--:|--:|--:|
| categorias | 10 | 10 | 0 | 0 | 0 |
| vendedores | 50 | 50 | 0 | 0 | 0 |
| compradores | 2,000 | 2,000 | 0 | 0 | 10 |
| productos | 500 | 500 | 0 | 0 | 0 |
| pedidos | 8,001 | 7,995 | 5 | 20 | 0 |
| detalle_pedido | 10,986 | 10,979 | 7 | 0 | 0 |
| pagos | 8,000 | 7,995 | 5 | 0 | 0 |
| catalogo | 500 | 500 | 0 | 0 | 0 |
| resenas | 3,000 | 2,990 | 10 | 0 | 0 |
| mensajerias | 4 | 4 | 0 | 0 | 0 |
| envios | 7,432 | 7,421 | 11 | 0 | 0 |
| clickstream | 115,856 | 115,806 | 50 | 0 | 0 |

Las cifras coinciden con el ruido inyectado: los 5 pedidos con monto no positivo arrastran 7 líneas, 5 pagos y 5 envíos (R09); las reseñas rechazadas son 6 por puntaje y 4 por producto inexistente; los 50 eventos duplicados se eliminan. «Filas leídas» de `pedidos` es 8,001 porque una prueba automática actualizó una fila y NiFi extrajo su nueva versión, que R08 consolida. En un ambiente reiniciado la regla R01 puede rechazar más eventos, porque NiFi vuelve a entregar los de un lote en curso (en una corrida anterior fueron 536).

Las reglas se verifican con 55 pruebas unitarias y 9 de integración contra MinIO. La ejecución es idempotente: dos corridas sobre el mismo `raw` producen los mismos objetos.

# 5. Modelo dimensional

![Esquema en estrella: dos hechos y cinco dimensiones](img/modelo-dimensional.svg)

El almacén es el esquema `dw` de la base `dw` y se carga desde `curated` con `python -m dw.run all`.

| Hecho | Una fila es | Medidas aditivas |
|---|---|---|
| `fact_actividad_producto` | un día, un producto, su vendedor y un canal con eventos o ventas | `visitas`, `agregados_carrito`, `checkouts`, `compras_click`, `unidades`, `monto` y `pedidos` (no aditivo entre productos, D-24) |
| `fact_despachos` | un pedido despachado | `despachos`, `entregas`, `horas_despacho`, `horas_entrega` |

Las dimensiones son `dim_tiempo`, `dim_producto` (con su categoría), `dim_vendedor`, `dim_canal` y `dim_mensajeria`, con clave sustituta, clave natural única y miembro desconocido -1 (excepto el tiempo). Las tasas y promedios son siempre razón de sumas (por ejemplo `sum(horas_despacho) / sum(despachos)`), nunca un promedio de promedios.

**Cubo OLAP** (`dw/sql/cube.sql`): `v_cubo_ventas_rollup` (`ROLLUP` año, mes, día por categoría), `v_cubo_embudo_cube` (`CUBE` canal por categoría con las tasas del embudo), `mv_despachos_mes` (vista materializada por mes, mensajería y vendedor, con índice único y `REFRESH CONCURRENTLY`) y `v_despachos_rollup` (`ROLLUP` mes por mensajería). Las filas de subtotal se identifican con `GROUPING()` mediante columnas `nivel_*`.

**Validación.** `python -m dw.run validate` recalcula 21 controles directamente desde `curated` (filas por dimensión, suma de `monto`, `unidades`, eventos por tipo, despachos y entregas) y los compara con el almacén; cualquier diferencia termina con código 1. Las pruebas del almacén comprueban además que ninguna tabla contiene `correo`, `direccion` ni una clave de comprador.

Conteos del almacén tras la ejecución limpia (`dim_tiempo` crece con los eventos en vivo del productor, que tienen fecha de hoy): `dim_tiempo` 93 días, `dim_producto` 500, `dim_vendedor` 50, `dim_canal` 2, `dim_mensajeria` 4 (más el miembro desconocido -1 en las cuatro últimas), `fact_actividad_producto` 46,687 filas y `fact_despachos` 7,421 filas. La validación de esa corrida fue correcta en los 21 controles; por ejemplo, `monto` suma 1,344,209,900 colones y 15,386 unidades tanto en `curated` como en el almacén, y el total del `ROLLUP` coincide con el de la tabla de hechos.

# 6. Matriz de selección de SGBD

El curso pide una matriz de decisión ponderada que justifique cada motor con mediciones propias. El módulo `bench/` mide con los mismos datos sembrados: PostgreSQL contra MongoDB (inserción masiva de pedidos, búsqueda de un pedido con sus líneas, agregación por categoría y mes, consulta de catálogo con atributos variables y actualización puntual), Kafka (ingesta y latencia de extremo a extremo, con PostgreSQL y MongoDB como referencia) y MinIO contra el sistema de archivos local. Cada carga hace calentamiento, siete repeticiones y reporta mediana y p95; los resultados están versionados en `docs/benchmarks/` junto con el entorno (Windows 11 Pro, Docker con 24 CPU y 7.2 GB de RAM, PostgreSQL 16.16, MongoDB 7.0.48, Kafka 3.8.1, MinIO 2025.4.22).

Reglas que mantienen honesta la matriz (D-43 a D-45): mismos datos lógicos, modelo idiomático de cada motor, respuestas verificadas contra una verdad calculada en Python, configuración por defecto con durabilidad alineada, puntajes de rendimiento **calculados** a partir de las medianas (no digitados) y opciones no medidas etiquetadas como tales.

Mediciones clave de la corrida versionada:

| Carga | PostgreSQL | MongoDB |
|---|---:|---:|
| Inserción de 20,000 pedidos con sus líneas (mediana) | 342 ms | 147 ms |
| Búsqueda de un pedido con sus líneas (mediana) | 0.222 ms | 0.290 ms |
| Agregación de monto por categoría y mes (mediana) | 13.3 ms | 19.8 ms |
| Consulta de catálogo con atributos variables (mediana) | 0.286 ms (JSONB con GIN) | 0.843 ms |
| Actualización de un registro (mediana) | 1.13 ms | 1.39 ms |

Kafka ingiere una mediana de 460,527 eventos por segundo (MongoDB 126,853 y PostgreSQL 110,290) con 0.547 ms de latencia de producción a consumo; MinIO escribe 157 MB/s y lee 810 MB/s.

**Resultado por rol** (total ponderado de 1 a 5):

| Rol | Motor elegido por la matriz | Total | Segundo lugar | Total |
|---|---|---:|---|---:|
| 1. OLTP | PostgreSQL 16 | 4.70 | MySQL 8 (no medido) | 4.25 |
| 2. Almacén de datos | PostgreSQL 16 | 4.70 | ClickHouse (no medido) | 3.95 |
| 3. Catálogo y reseñas | **PostgreSQL 16 con JSONB y GIN** | **4.35** | **MongoDB 7** | **4.00** |
| 4. Flujo de eventos | Apache Kafka 3.8 | 4.65 | RabbitMQ (no medido) | 3.15 |
| 5. Almacenamiento del lago | MinIO | 3.95 | HDFS (no medido) | 3.55 |

Para el rol 3 la matriz favorece a PostgreSQL con JSONB (4.35) sobre MongoDB (4.00), y duplicar cualquier peso individual no cambia ese resultado. **No se ajustó la matriz para favorecer a MongoDB**; el resultado se reporta tal cual. El proyecto mantiene MongoDB por una razón distinta de la puntuación (decisión D-47): el caso se construye sobre fuentes heterogéneas y se espera una fuente documental entre ellas; el catálogo y las reseñas son la *fuente* que NiFi extrae, la calidad consolida sus versiones y el respaldo la cubre. Sustituirla cambiaría el paisaje de fuentes, y con 500 documentos la diferencia de velocidad medida es irrelevante. Si el curso permitiera un catálogo solo en PostgreSQL, la matriz respaldaría esa opción.

**Límites** (D-46): un portátil con Docker Desktop, un nodo por motor y configuración por defecto; datos pequeños (decenas de miles de filas); las alternativas no medidas (MySQL, ClickHouse, DuckDB, Elasticsearch, RabbitMQ, Redis Streams, HDFS) se puntuaron con características documentadas y son la parte más débil de la matriz. El detalle completo está en `docs/dbms-selection.md`.

# 7. Seguridad y normativa

La plataforma trabaja con datos sintéticos, pero los controles son los que necesitaría un despliegue real (detalle en `docs/security.md`).

**Clasificación según la Ley N.º 8968** (Protección de la Persona frente al Tratamiento de sus Datos Personales). La ley distingue datos de acceso irrestricto, de acceso restringido y sensibles. Los nombres, correos, direcciones e identificadores de compradores se tratan como **acceso restringido**; no se recolecta ningún dato sensible (origen, creencias, salud o vida sexual) y los pagos nunca guardan datos de tarjeta. El documento `docs/security.md` clasifica cada campo de cada fuente.

> Nota de verificación: los números de artículo de la Ley N.º 8968 citados en `docs/security.md` y en este informe (alcance, definiciones, categorías de datos, consentimiento, derechos de acceso, rectificación y supresión, seguridad y confidencialidad) se redactaron de memoria del texto público y **deben verificarse contra el texto oficial** de la ley antes de la entrega.

| Control | Implementación | Prueba |
|---|---|---|
| Mínimo privilegio | Roles `nifi_ingest`, `soporte`, `bi_lector`, `respaldo` y el usuario `mongo_lector`; ninguno es superusuario ni dueño; se revoca `CONNECT` a `PUBLIC` | 58 pruebas de seguridad que se conectan con cada rol y esperan `permission denied` |
| Enmascaramiento | `soporte` solo ve las vistas `seguridad.v_compradores_enmascarado` y `seguridad.v_pedidos_soporte` (el nombre, el correo y la dirección del comprador se muestran enmascarados) | misma suite |
| Seudonimización | el identificador del comprador se reemplaza por un HMAC-SHA256 con clave (`PSEUDONYM_KEY`); nombre, correo y dirección no llegan a curated | pruebas de `quality` que buscan correo y dirección en curated y rejected |
| Minimización | el almacén no tiene datos de compradores (D-21) | prueba del almacén sobre nombres de columnas |
| Retención | `raw` 365 días, `rejected` 90, `reports` 180, `backups` 30 (siempre se conserva el último); ejecución en seco por defecto | `security/tests/test_retention.py` |

La seudonimización no es anonimización: con la clave se puede recalcular el seudónimo de un comprador conocido, lo que permite atender solicitudes de acceso o supresión, pero curated sigue siendo dato personal en sentido legal con riesgo mucho menor que `raw`.

# 8. Respaldo y restauración

`docker compose run --rm backup` ejecuta `pg_dump` (formato personalizado) de `marketplace` y `dw` con el rol de solo lectura `respaldo` y `mongodump` con `mongo_lector`, y guarda los artefactos en `s3://datalake/backups/fecha=AAAA-MM-DD/<id>/` junto con `manifest.json`, que contiene SHA-256, tamaño y conteo de filas o documentos de cada artefacto (D-33).

`docker compose run --rm restore`:

1. descarga los artefactos y recalcula SHA-256 y tamaño;
2. si algo difiere, termina con código 2 (`CHECKSUM MISMATCH`) **antes de tocar ninguna base de datos**;
3. restaura solo en destinos de prueba (`marketplace_restore`, `dw_restore` y `marketplace_restore` en MongoDB); el código se niega a eliminar cualquier nombre que no termine en `_restore`;
4. cuenta filas y documentos y los compara con el manifiesto (código 1 si hay diferencia).

**Prueba de manipulación.** `python -m security.tamper` cambia un byte de `dw.dump` en MinIO (conserva el original como `dw.dump.orig`); la restauración siguiente imprime el digest esperado y el obtenido, termina con código 2 y no crea ninguna base de datos; `--undo` devuelve el archivo. En la verificación de esta fase, una restauración correcta recuperó 29,546 filas de `marketplace`, 53,378 de `dw` y 3,500 documentos de MongoDB, todos iguales a los del manifiesto.

**Límites:** los respaldos viven en el mismo MinIO que el lago (no son una copia externa), el manifiesto está verificado por hash pero no firmado y no hay respaldo programado (D-36); restaurar sobre las bases activas es un paso manual deliberado.

# 9. Dashboard de Metabase

El dashboard «Marketplace: decisiones comerciales» se crea solo al hacer `docker compose up`: el contenedor `metabase-init` crea el usuario administrador, registra el almacén como el rol de solo lectura `bi_lector` (nunca como dueño) y crea o actualiza las preguntas y el dashboard desde las definiciones versionadas en `metabase/dashboard/`, de forma idempotente (D-37, D-38). Tiene **9 gráficos** y **4 filtros** conectados a las tarjetas que los pueden usar (D-39):

| Pregunta del caso | Gráficos (tipo, fuente) |
|---|---|
| 1. ¿Dónde cae el embudo? | Embudo (funnel, hecho), abandono entre etapas (barras apiladas, hecho), conversión por canal (barras, `v_cubo_embudo_cube`) |
| 2. ¿Muchas visitas y pocas ventas? | Productos del cuartil superior de visitas con menos unidades por 100 visitas (tabla), visitas contra unidades por producto (dispersión) |
| 3. ¿Vendedores lentos? | Diez vendedores más lentos (barras, `mv_despachos_mes`), horas de despacho y entrega por mensajería (barras) |
| Contexto | Ventas por mes (líneas) y ventas por categoría (barras), ambas desde `v_cubo_ventas_rollup` |

Filtros: **Categoría**, **Canal**, **Mes (AAAA-MM)** y **Mensajería**; sus listas se leen del almacén. Ninguna tarjeta suma `pedidos`, y «pedidos despachados» cuenta pedidos con envío, no pedidos realizados (D-41). La exportación del dashboard está en `metabase/export/dashboard-export.json` y `metabase-export --check` falla si difiere del dashboard en vivo (D-40). Las 59 pruebas de Metabase comprueban la conexión como `bi_lector`, que cada tarjeta se ejecuta con y sin filtros y que un filtro cambia el resultado.

**Límite reconocido:** el dashboard se verificó por la API de Metabase (cada tarjeta se ejecuta y los filtros funcionan), pero no se capturó en un navegador desde el entorno de automatización; no se incluye captura de pantalla en este informe.

# 10. Hallazgos para la decisión

La hoja de decisiones (`docs/decision-sheet.md`) documenta tres hallazgos con su consulta, acción recomendada y limitación. Las cifras se consultaron con el rol `bi_lector` sobre el estado cargado el 01/12/2026 (con datos sintéticos; los eventos del clickstream en vivo cambian las cifras en unas pocas unidades).

1. **El embudo se cae sobre todo antes del carrito, y por igual en los dos canales.** De 76,261 visitas, 18,915 agregan al carrito (24.8 %; se pierde el 75.2 %), 10,734 inician el checkout (56.7 % de los carritos) y 3,282 compran (30.6 % de los checkouts, se pierde el 69.4 %). La conversión de punta a punta es 4.30 %. Por canal el patrón es el mismo (visita a carrito 24.8 % en `app` y en `web`). *Acción:* dos pruebas A/B, una en la página de producto y otra en el checkout. *Limitación:* el embudo cuenta eventos, no personas ni sesiones.
2. **Ocho productos muy visitados casi no se venden.** Los ocho productos del cuartil superior de visitas con peor tasa suman 7,537 visitas (9.9 % del total) y venden 32 unidades: 0.42 unidades por 100 visitas contra 20.18 del catálogo completo. Los tres peores son Vestido Lite Nimbus (0 unidades en 957 visitas), Peluche Smart Zenit y Telefono Smart Nimbus. *Acción:* revisar precio, stock, variantes y contenido de los tres peores y bajar su posición en los listados si no hay explicación. *Limitación:* la tabla no distingue la causa (precio, stock o contenido).
3. **Cinco vendedores despachan en promedio 99.3 horas, más de cuatro veces el promedio del resto (21.7 horas).** Suman 732 de 7,421 pedidos despachados (9.9 %). La mensajería no lo explica: el tiempo hasta el despacho es parecido en las cuatro (28.7 a 30.2 horas). *Acción:* acuerdo de despacho de 48 horas con notificación a los cinco vendedores. *Limitación:* las horas no distinguen fines de semana, feriados ni falta de stock; se exigen al menos 10 pedidos por vendedor.

# 11. Prueba de ejecución limpia

El script `scripts/clean_run.sh` reconstruye todo desde cero y deja el ambiente cargado: `docker compose down -v`, `up -d --build`, espera a que todos los servicios estén saludables y a que NiFi termine de consumir el respaldo de Kafka, dispara el DAG `marketplace_pipeline` y espera su resultado, valida el almacén y el cubo, comprueba el aprovisionamiento de Metabase y ejecuta las ocho suites de pruebas (generadores, lago, calidad, almacén, DAG de Airflow, seguridad, Metabase y benchmarks), midiendo cada fase. El resumen observado se versiona en `docs/clean-run/`.

Resultado de la corrida del 02/12/2026 en Windows 11 Pro con Git Bash y Docker Desktop (24 CPU y 7.2 GB de RAM visibles para Docker), con las imágenes ya descargadas y construidas (una primera descarga en un equipo nuevo suma varios GB y varios minutos adicionales). Fuente: `docs/clean-run/clean-run-2026-12-02.md`.

| Fase | Resultado | Tiempo |
|---|---|---:|
| `docker compose down -v` | contenedores, red y volúmenes eliminados | 6 s |
| `docker compose up -d --build` | 9 contenedores en marcha al volver | 38 s |
| Servicios saludables | 7 servicios saludables y 6 trabajos de un solo uso terminados con código 0 | 8 s |
| Primeros datos crudos de cada fuente | 16 objetos en `raw/` | 19 s |
| NiFi al día con Kafka | retraso del consumidor 1; 7 objetos de clickstream | 1 min 15 s |
| DAG `marketplace_pipeline` | las 5 tareas en éxito | 38 s |
| Validación del almacén y del cubo | 21 controles correctos; 46,533 filas de actividad en esa corrida | 5 s |
| Aprovisionamiento de Metabase | salud correcta; exportación igual a la versionada | 7 s |
| Pruebas de generadores | 74 pasan | 3 s |
| Pruebas del lago (NiFi) | 67 pasan | 1 min 24 s |
| Pruebas de calidad | 64 pasan | 38 s |
| Pruebas del almacén | 61 pasan | 21 s |
| Pruebas del DAG de Airflow | 13 pasan | 3 s |
| Pruebas de seguridad | 58 pasan | 12 s |
| Pruebas de Metabase | 59 pasan | 12 s |
| Pruebas de benchmarks | 91 pasan | 8 s |
| Estado final | 8 contenedores arriba, ninguno en mal estado | 1 s |
| **Total** | **todas las fases pasaron** | **6 min 18 s** |

Desde que se ejecuta `docker compose up -d --build` hasta que el dashboard y el almacén tienen datos pasan unos 3 minutos (la mayor parte es la espera de la ingesta de Kafka); las 8 suites suman cerca de 3 minutos. Dos hallazgos de la preparación de esta prueba, ambos corregidos en el script y registrados en D-49: (1) en un primer intento el script esperaba el resultado del DAG con `airflow dags state`, que no acepta el identificador de la corrida, y quedó esperando hasta que se interrumpió; (2) la ejecución automática del DAG que dispara el planificador apenas aparecen los primeros objetos de `raw` validó un lago incompleto (leyó 107,943 eventos de clickstream cuando el respaldo de Kafka tiene unos 115,000 más los eventos en vivo); por eso el script espera ahora a que NiFi consuma el respaldo de Kafka antes de disparar su propia ejecución.

# 12. Herramientas de este informe

El informe se escribe en Markdown (`docs/report/informe-tecnico.md`) y el PDF se genera dentro de Docker con pandoc y WeasyPrint, de modo que no hace falta instalar nada en el equipo (D-48):

```bash
docker compose run --rm --build report
```

El resultado es `docs/report/informe-tecnico.pdf`. Los diagramas son archivos SVG escritos a mano en `docs/report/img/`. Una prueba (`bash scripts/tests/test_report_source.sh`) verifica que el informe contenga todas las secciones exigidas por el curso.

# 13. Limitaciones

- **Datos sintéticos.** Todas las cifras describen el conjunto generado con la semilla del grupo; no son ventas reales y las conclusiones del negocio son ilustrativas.
- **Un solo equipo y configuración por defecto.** Las mediciones se hicieron en un portátil dentro de Docker Desktop, con un nodo por motor; los resultados cambian entre corridas y no sustituyen una prueba a escala (D-46). Las alternativas no medidas se puntuaron con características documentadas.
- **Ingesta.** La extracción incremental de PostgreSQL por `updated_at` no ve borrados físicos (D-10); MongoDB se copia completo cada día (D-11); Kafka entrega al menos una vez, por lo que hay eventos duplicados que la regla R01 elimina (D-12).
- **Calidad y carga completas.** La etapa de calidad y la carga del almacén se reconstruyen completas en cada corrida (D-15, D-23): es simple y correcto, pero el costo crece con el volumen; un despliegue real procesaría solo las particiones nuevas.
- **Seguridad.** Una sola cuenta raíz de MinIO para todos los servicios; contraseñas y clave de seudonimización de desarrollo; tráfico sin TLS dentro de la red de Docker; `raw` conserva los datos originales de los compradores y se acota solo por retención; no hay bitácora de auditoría de lecturas (`docs/security.md`, sección 6).
- **Normativa.** Los números de artículo de la Ley N.º 8968 deben verificarse contra el texto oficial; el informe no es asesoría legal.
- **Respaldo.** Los respaldos están en el mismo MinIO que el lago, el manifiesto no está firmado y no hay programación automática (D-33, D-36).
- **Imágenes y herramientas.** La imagen de MinIO es una compilación congelada de Bitnami (D-02) y NiFi 1.x no tiene autenticación (D-05).
- **Dashboard.** No se verificó visualmente en un navegador desde el entorno de automatización; las tarjetas muestran error hasta que el pipeline construye el almacén y el cubo (D-41, D-29); el mes final (11/2026) está incompleto (termina el día 29).
- **Embudo.** Cuenta eventos, no personas; el generador de clickstream y el de pedidos son independientes, por lo que las compras por clic no coinciden con los pedidos del sistema transaccional.
- **Video de demostración.** El guion está en `docs/demo-script.md`; la grabación es tarea del equipo.

# 14. Equipo

| Integrante | Cédula |
|---|---|
| Josué David Solís Gamboa | 208540405 |
| Bernal Santiago Vargas Solís | 208690460 |

Curso ISW-623 Bases de Datos Avanzadas, Grupo 12, caso «Marketplace de comercio electrónico». Fecha límite de entrega: 08/12/2026. La semilla del grupo es 208540405 + 208690460 = 417230865.
