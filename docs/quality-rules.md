# Data quality rules (raw -> curated / rejected)

The quality stage reads every raw object of an entity, applies the rules below and writes:

| Zone | Path | Content |
|---|---|---|
| curated | `curated/<entity>/fecha=YYYY-MM-DD/part-0000.parquet` | accepted rows, partitioned by **business date** (reference entities: one file, `curated/<entity>/part-0000.parquet`) |
| rejected | `rejected/<entity>/fecha=<run date>/part-0000.parquet` | rejected rows with their original columns plus `rule_id`, `motivo` (reason, in Spanish) and `raw_object` (raw file it came from) |
| report | `reports/quality/fecha=<run date>/quality_report.json` | rows read / consolidated / accepted / rejected / corrected / flagged per entity and per rule |

All three live in the MinIO bucket `datalake`. Dates in paths are ISO (`YYYY-MM-DD`, see D-07); the printed summary uses dd/mm/yyyy.

## Rules

Actions: **reject** moves the row to the rejected zone, **correct** fixes the value and keeps the row, **flag** keeps the row and marks it. Rules run in id order; a row is rejected once, by the first reject rule that fires. Counts below are for the default seed (`417230865`) on a stack with the default dirty-data configuration.

| Id | Entity | Action | Condition | Motivo / effect | Expected count |
|---|---|---|---|---|---|
| R01 | clickstream | reject | `event_id` already seen (first occurrence is kept) | Evento duplicado: event_id ya recibido | 50 injected, plus any Kafka/NiFi redelivery (536 on a stack that was restarted) |
| R02 | pedidos | reject | `monto <= 0` | Monto menor o igual a cero | 5 |
| R03 | resenas | reject | `puntaje` < 1 or > 5 | Puntaje fuera del rango 1 a 5 | 6 |
| R04 | envios | reject | `fecha_entrega < fecha_despacho` (null delivery date is fine) | Fecha de entrega anterior a la fecha de despacho | 6 |
| R05 | pedidos, clickstream | correct | `canal` with spaces or capitals (`"WEB "`) -> trimmed, lower case, one of `web`, `app` | corrected in place | 20 |
| R06 | compradores | flag | `correo` does not match `^[^@\s]+@[^@\s]+\.[^@\s]+$` | `flag_correo_invalido = true`, row kept | 10 |
| R07 | resenas | reject | `producto_id` not in curated `productos` | Reseña de un producto que no existe | 4 |
| R08 | all but clickstream | correct (consolidate) | several versions of one key: keep the one with the latest `updated_at` / `actualizado_en`; without a version column the later raw object wins | older versions dropped | varies (every extra raw version) |
| R09 | detalle_pedido, pagos, envios | reject | `pedido_id` not in curated `pedidos` (parent rejected or missing) | El pedido asociado fue rechazado o no existe | 17 (7 + 5 + 5 for the 5 rejected orders) |
| R10 | pedidos, resenas, envios, clickstream | reject | a required column (`required` in `entities.py`) is null or unparseable | Campo obligatorio vacío o con formato inválido | 0 |
| R11 | pedidos, clickstream | reject | `canal` not `web` / `app` after R05 | Canal desconocido (se esperaba web o app) | 0 |

Every rule is one function in `quality/rules.py`; `quality_report.json` -> `rules` lists the same registered rules with their counts per run.

### Processing order per entity

1. Read all raw objects (`raw/<source>/<entity>/`, key order = ingestion order) and type the columns.
2. R08: keep the latest version of each key.
3. Validation rules in id order (R01 ... R11).
4. Curated rows sorted by key and written by business date; rejected rows written with `rule_id` / `motivo`.

Entities are processed in dependency order (categorias, vendedores, compradores, productos, pedidos, detalle_pedido, pagos, catalogo, resenas, mensajerias, envios, clickstream) because R07 and R09 look at the accepted rows of `productos` and `pedidos`.

### Partition keys

| Entity | `fecha=` is |
|---|---|
| pedidos | date of `fecha_pedido` |
| detalle_pedido, pagos | date of the parent order (`pedidos.fecha_pedido`) |
| envios | date of `fecha_despacho` |
| resenas | date of `fecha` |
| clickstream | date of `ts` |
| categorias, vendedores, compradores, productos, catalogo, mensajerias | not partitioned (small reference data, one file) |

Personal data (`correo`, `direccion`) is still present in curated; masking and pseudonymisation are applied later (security task).

## How to run

```bash
docker compose up -d --build                                   # stack, and wait for NiFi to write raw
docker compose run --rm --build quality                        # all entities
docker compose run --rm quality python -m quality.run --entity pedidos --entity pagos
docker compose run --rm quality python -m quality.run --run-date 2026-11-30
docker compose exec airflow python -m quality.run              # same code inside the Airflow container
```

The run prints the summary and writes the report. A run with `--entity` writes the report of that day with only those entities, so run without `--entity` to refresh the full report. Rejected rows of an entity are replaced on every run (the history is kept in the dated reports).

Tests (unit tests use an in-memory lake; integration tests run against MinIO and need NiFi raw data):

```bash
docker compose run --rm quality-tests pytest -c quality/pytest.ini -q quality/tests -m "not integration"   # seconds
docker compose run --rm quality-tests                                                                    # everything, about 20 s
```

## How to add a rule

1. Open `quality/rules.py`. `from .registry import ... rule` and the action constants (`REJECT`, `CORRECT`, `FLAG`) are already imported at the top.
2. Append a function with the `@rule(...)` decorator. The function receives the entity's DataFrame `df` (typed columns, see `entities.py`) and the context `ctx`, and returns a boolean Series: `True` where the rule applies.

   Reject (rows go to rejected with the motivo):

   ```python
   @rule("R12", "pagos", REJECT,
         description="monto de pago <= 0",
         motivo="Monto de pago menor o igual a cero")
   def pago_positivo(df, ctx):
       return df["monto"] <= 0
   ```

   Correct (change `df` in place, return the rows you changed):

   ```python
   @rule("R13", "pedidos", CORRECT, description="estado en minúsculas")
   def estado_en_minusculas(df, ctx):
       fixed = df["estado"].str.strip().str.lower()
       changed = fixed != df["estado"]
       df["estado"] = fixed
       return changed
   ```

   Flag (add a column, return the flagged rows):

   ```python
   @rule("R14", "productos", FLAG, description="precio mayor a 5 millones")
   def precio_alto(df, ctx):
       high = df["precio"] > 5_000_000
       df["flag_precio_alto"] = high
       return high
   ```

3. Use a new id (`R12`, `R13`, ...). Ids must be unique and the number decides the execution order. A reject rule must have a `motivo`; the entity names must exist in `quality/entities.py`.
4. To compare with another entity (referential check) use `ctx.get("productos")` (accepted rows of that entity); the entity must come earlier in `ENTITIES`.
5. Run it: `docker compose run --rm quality python -m quality.run --entity pagos`. `./quality` is mounted into the container, so there is no rebuild. The rule appears in the summary, in `quality_report.json` and (for reject rules) in `rejected/<entity>/`.
6. Add a unit test next to the others (`quality/tests/test_rules.py`) and a row to the table in this document.

Adding a new column to the checks of a new entity also needs one `Entity(...)` line in `quality/entities.py` (source, key, column types, partition).
