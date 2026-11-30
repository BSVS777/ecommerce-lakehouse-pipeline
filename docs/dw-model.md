# Data warehouse: star schema

PostgreSQL database `dw`, schema `dw`. Built from the curated zone by the `dw/` package (`python -m dw.run all`). Design decisions: D-20 to D-25 in [`decisions.md`](decisions.md).

It answers the three business questions of the project:

| Question | Where |
|---|---|
| Where does the conversion funnel drop? | `fact_actividad_producto`: visitas -> agregados_carrito -> checkouts -> compras_click |
| Which products are viewed a lot but sold little? | `fact_actividad_producto`: `visitas` against `unidades` per product |
| Which sellers are slowest to dispatch? | `fact_despachos`: `horas_despacho` per seller |

## Star schema

```mermaid
erDiagram
    dim_tiempo ||--o{ fact_actividad_producto : "tiempo_sk"
    dim_producto ||--o{ fact_actividad_producto : "producto_sk"
    dim_vendedor ||--o{ fact_actividad_producto : "vendedor_sk"
    dim_canal ||--o{ fact_actividad_producto : "canal_sk"
    dim_tiempo ||--o{ fact_despachos : "tiempo_sk (dispatch date)"
    dim_vendedor ||--o{ fact_despachos : "vendedor_sk"
    dim_canal ||--o{ fact_despachos : "canal_sk"
    dim_mensajeria ||--o{ fact_despachos : "mensajeria_sk"

    dim_tiempo {
        int tiempo_sk PK
        date fecha UK
        smallint dia
        smallint mes
        text nombre_mes
        text anio_mes
        smallint trimestre
        smallint anio
        smallint semana_iso
        smallint dia_semana
        text nombre_dia
        boolean es_fin_de_semana
    }
    dim_producto {
        int producto_sk PK
        int producto_id UK
        text nombre
        text categoria
        numeric precio_lista
        boolean activo
    }
    dim_vendedor {
        int vendedor_sk PK
        int vendedor_id UK
        text nombre
        text provincia
    }
    dim_canal {
        int canal_sk PK
        text canal UK
        text descripcion
    }
    dim_mensajeria {
        int mensajeria_sk PK
        int mensajeria_id UK
        text nombre
        text cobertura
    }
    fact_actividad_producto {
        int tiempo_sk PK
        int producto_sk PK
        int vendedor_sk PK
        int canal_sk PK
        int visitas
        int agregados_carrito
        int checkouts
        int compras_click
        int pedidos
        int unidades
        numeric monto
    }
    fact_despachos {
        int pedido_id PK
        int tiempo_sk FK
        int vendedor_sk FK
        int canal_sk FK
        int mensajeria_sk FK
        smallint despachos
        smallint entregas
        numeric horas_despacho
        numeric horas_entrega
    }
```

## Grain

| Fact | One row is... | Key (enforced) | Source |
|---|---|---|---|
| `fact_actividad_producto` | one **day** x one **product** x its **seller** x one **channel** that had funnel events or sales | primary key `(tiempo_sk, producto_sk, vendedor_sk, canal_sk)` | clickstream (counts per `tipo`, by event date) + order lines (sales, by order date and channel) |
| `fact_despachos` | one **dispatched order** (one shipment) | primary key `pedido_id` (degenerate dimension) | `envios` joined to `pedidos` |

Two facts because dispatch is an order-level event: at product grain an order with several products would repeat its dispatch hours (D-20). Days without any event or sale for a product have **no row** (sparse fact); the calendar is complete in `dim_tiempo`.

## Measures (all additive)

| Fact | Measure | Meaning | Add up over |
|---|---|---|---|
| `fact_actividad_producto` | `visitas` | events `view` | everything |
| | `agregados_carrito` | events `add_to_cart` | everything |
| | `checkouts` | events `checkout` | everything |
| | `compras_click` | events `purchase` | everything |
| | `unidades` | units sold (`cantidad`) | everything |
| | `monto` | sold amount (sum of `subtotal`), colones | everything |
| | `pedidos` | orders that contain the product that day on that channel | time, channel, seller; **not across products** (an order with two products counts twice) |
| `fact_despachos` | `despachos` | always 1 | everything |
| | `entregas` | 1 when the shipment has a delivery date | everything |
| | `horas_despacho` | hours from the order to the dispatch | everything |
| | `horas_entrega` | hours from the dispatch to the delivery (NULL until delivered) | everything |

Averages and rates are **ratios of sums**, never an average of the stored values:

| Indicator | Formula |
|---|---|
| Conversion visit -> cart | `sum(agregados_carrito) / sum(visitas)` |
| Cart -> checkout | `sum(checkouts) / sum(agregados_carrito)` |
| Checkout -> purchase | `sum(compras_click) / sum(checkouts)` |
| Units per visit | `sum(unidades) / sum(visitas)` |
| Average dispatch time (h) | `sum(horas_despacho) / sum(despachos)` |
| Average delivery time (h) | `sum(horas_entrega) / sum(entregas)` |

```sql
-- funnel (question 1)
SELECT sum(visitas) AS visitas, sum(agregados_carrito) AS carrito, sum(checkouts) AS checkouts, sum(compras_click) AS compras,
       round(100.0 * sum(agregados_carrito) / sum(visitas), 1)  AS pct_visita_a_carrito,
       round(100.0 * sum(checkouts) / sum(agregados_carrito), 1) AS pct_carrito_a_checkout,
       round(100.0 * sum(compras_click) / sum(checkouts), 1)     AS pct_checkout_a_compra
FROM dw.fact_actividad_producto;

-- viewed a lot, sold little (question 2)
SELECT p.nombre, p.categoria, sum(f.visitas) AS visitas, sum(f.unidades) AS unidades,
       round(sum(f.unidades)::numeric / nullif(sum(f.visitas), 0), 3) AS unidades_por_visita
FROM dw.fact_actividad_producto f JOIN dw.dim_producto p USING (producto_sk)
GROUP BY p.nombre, p.categoria ORDER BY sum(f.visitas) DESC, 5 LIMIT 20;

-- slowest sellers to dispatch (question 3)
SELECT v.nombre, sum(f.despachos) AS despachos, round(sum(f.horas_despacho) / sum(f.despachos), 1) AS horas_promedio
FROM dw.fact_despachos f JOIN dw.dim_vendedor v USING (vendedor_sk)
GROUP BY v.nombre ORDER BY horas_promedio DESC LIMIT 10;
```

## Dimensions

| Dimension | Surrogate key | Natural key (UNIQUE) | Attributes | Source |
|---|---|---|---|---|
| `dim_tiempo` | `tiempo_sk` | `fecha` (date) | dia, mes, nombre_mes, anio_mes, trimestre, anio, semana_iso, dia_semana (1 = lunes), nombre_dia, es_fin_de_semana | generated for every day between the first and the last date found in curated (91 days with the default data) |
| `dim_producto` | `producto_sk` | `producto_id` | nombre, categoria (denormalized), precio_lista, activo | curated `productos` + `categorias` |
| `dim_vendedor` | `vendedor_sk` | `vendedor_id` | nombre, provincia | curated `vendedores` (no `correo`) |
| `dim_canal` | `canal_sk` | `canal` | descripcion | `web`, `app` and any other value found in curated |
| `dim_mensajeria` | `mensajeria_sk` | `mensajeria_id` | nombre, cobertura | curated `mensajerias` |

- Surrogate keys are `GENERATED BY DEFAULT AS IDENTITY` integers; the unknown member of each dimension (except time) has key **-1** (D-22).
- Dimensions are type 1: an attribute that changes is overwritten (D-23).
- Buyers are not in the warehouse and no table has `correo` or `direccion` (D-21).
- Foreign keys of both facts are enforced and indexed; measures have `CHECK >= 0`.

## Load and validation

```bash
docker compose up -d --build
docker compose run --rm quality                      # curated zone must exist
docker compose run --rm --build dw                   # = python -m dw.run all
docker compose run --rm dw python -m dw.run validate # only compare with curated (exit status 1 on mismatch)
docker compose exec airflow python -m dw.run all     # same code inside the Airflow container
```

`python -m dw.run <command>`: `ddl` (schema, tables, indexes, unknown members), `dims` (upsert), `facts` (full reload), `validate`, `all`.

1. **DDL** (`dw/sql/ddl.sql`): every statement is `IF NOT EXISTS` / `ON CONFLICT DO NOTHING`.
2. **Dimensions** are built from curated and upserted by natural key: new members get the next surrogate key, existing ones keep theirs.
3. **Facts** are aggregated to their grain in memory with the surrogate keys of the dimensions, then `DELETE` + `COPY` run inside one transaction. Rerunning gives identical rows.
4. **Validation** recomputes the expected values from curated (plain pandas) and compares:

   | Check | Curated side | Warehouse side |
   |---|---|---|
   | rows per dimension | distinct natural keys (calendar days for `dim_tiempo`) | `count(*)` without the unknown member |
   | `monto` | `sum(detalle_pedido.subtotal)` | `sum(monto)` |
   | `unidades` | `sum(detalle_pedido.cantidad)` | `sum(unidades)` |
   | orders per product | distinct `(pedido_id, producto_id)` | `sum(pedidos)` |
   | events per type | count of `view`, `add_to_cart`, `checkout`, `purchase` | `sum` of the matching measure |
   | rows of the activity fact | distinct (day, product, channel) | `count(*)` |
   | dispatches, deliveries, hours | distinct `pedido_id` of `envios`, non-null `fecha_entrega`, hours from the timestamps | `count(*)`, `sum(entregas)`, `sum(horas_*)` |

   It also prints `rows_unknown_producto` and `rows_unknown_mensajeria` (information only). The result goes to the console and to `reports/dw/fecha=<run date>/validation.json` in MinIO.

Row counts with the default data (`417230865`): `dim_tiempo` 91, `dim_producto` 500 (+1 unknown), `dim_vendedor` 50 (+1), `dim_canal` 2 (+1), `dim_mensajeria` 4 (+1), `fact_actividad_producto` 46,924, `fact_despachos` 7,421. Counts of the facts move slightly when live clickstream events reach curated.

## How to change the grain

The facts are rebuilt completely on every load, so a new grain is a code change plus `python -m dw.run all`. Three typical requests:

**1. Funnel per hour of the day instead of per day** (finer grain of `fact_actividad_producto`)

1. `dw/sql/ddl.sql`: add `dim_hora` (`hora_sk`, `hora` 0..23, `franja`) with its 24 rows and a `hora_sk` column in `fact_actividad_producto`; add it to the primary key.
2. `dw/model.py`: add a `build_dim_hora()`, add `hora_sk` to `ACTIVIDAD_GRAIN` and to `FACT_COLUMNS`, and compute it in `_activity_keys` from the timestamp (`ts.dt.hour`; for order lines use `fecha_pedido.dt.hour`).
3. `dw/db.py` / `dw/load.py`: register the dimension in `NATURAL_KEY`, `KEY_MAP_TABLES` and `dimension_frames`.
4. Dropping a table is not part of the idempotent DDL, so drop the old fact once: `DROP TABLE dw.fact_actividad_producto;` and run `python -m dw.run all`.
5. Update the grain test in `dw/tests/test_model.py` and the diagram above.

**2. Weekly or monthly instead of daily** (coarser grain, no table change)

Nothing is reloaded: group by an attribute of the calendar. Every measure is additive, so aggregating is exact:

```sql
SELECT t.anio, t.semana_iso, sum(f.visitas) AS visitas, sum(f.unidades) AS unidades
FROM dw.fact_actividad_producto f JOIN dw.dim_tiempo t USING (tiempo_sk)
GROUP BY t.anio, t.semana_iso ORDER BY 1, 2;          -- use t.anio_mes for months
```

To store the coarser grain physically, change the date key in `_activity_keys` to the first day of the week or month and keep the same unique key. Averages stay ratios of sums.

**3. Dispatch per seller and day instead of per order**

Aggregate `fact_despachos` in a view or materialized view (`GROUP BY tiempo_sk, vendedor_sk` with `sum(despachos)`, `sum(horas_despacho)`); averages are `sum(horas_despacho) / sum(despachos)`. Keep the order-grain fact: it lets any other grouping (carrier, channel) be answered without reloading.

After any change run `docker compose run --rm dw-tests` and `docker compose run --rm dw python -m dw.run all`; validation must still pass.

## OLAP cube

`dw/sql/cube.sql` builds the cube objects on top of the facts. They are the objects Metabase reads; the reasons and limits are in `docs/decisions.md` D-27 and D-28. Build or refresh them with `python -m dw.run cube` (the last task of the DAG does the same).

| object | type | operator | levels | answers |
|---|---|---|---|---|
| `v_cubo_ventas_rollup` | view | `ROLLUP (anio, anio_mes, fecha), ROLLUP (categoria)` | day, month, year, total, each with and without category | sales (`monto`, `unidades`, `pedidos_producto`) over time and by category |
| `v_cubo_embudo_cube` | view | `CUBE (canal, categoria)` | channel x category, channel, category, total | funnel counts and conversion rates |
| `mv_despachos_mes` | **materialized view** | `GROUP BY` month, carrier, seller | one row per month, carrier and seller | dispatch and delivery hours per carrier and seller |
| `v_despachos_rollup` | view | `ROLLUP (anio_mes, mensajeria)` over `mv_despachos_mes` | month x carrier, month, total | average dispatch and delivery time |

Subtotal rows carry a label built with `GROUPING()` (`nivel_tiempo`, `nivel_categoria`, `nivel`), so filter on the label, not on `IS NULL`:

```sql
SELECT categoria, monto, unidades FROM dw.v_cubo_ventas_rollup
WHERE nivel_tiempo = 'total' AND nivel_categoria = 'categoria' ORDER BY monto DESC;      -- sales per category
SELECT canal, tasa_visita_compra FROM dw.v_cubo_embudo_cube WHERE nivel = 'canal';        -- conversion per channel
SELECT mensajeria, despachos, horas_despacho_promedio FROM dw.v_despachos_rollup
WHERE nivel = 'mes_mensajeria' AND anio_mes = '2026-10';                                  -- carriers in a month
```

Additivity: `pedidos` of the fact is **not** additive across products (D-24), so the cube calls the additive count `pedidos_producto` (order-product pairs) and has no column named `pedidos`. Rates and averages are ratios of sums at every level; the average columns of the materialized view are for reading one row, and any aggregation over several rows must divide summed hours by summed `despachos`.

## Tests

```bash
docker compose run --rm dw-tests pytest -c dw/pytest.ini -q dw/tests -m "not integration"   # unit tests, seconds
docker compose run --rm dw-tests                                                             # unit + integration (stack up, curated present)
```

Cube tests (`dw/tests/test_cube.py`) check that the SQL file uses `ROLLUP`, `CUBE`, `GROUPING` and an idempotent materialized view, that the grand total of every level equals the fact totals, that subtotals equal their parts, that the materialized view matches `fact_despachos`, is stale until refreshed and refreshes idempotently, and that `python -m dw.run cube` works.

Unit tests cover the calendar, the dimensions, both fact aggregations (grain uniqueness, additive sums, unknown members, hours) without a database. Integration tests apply the DDL twice, load, validate, check the primary and foreign keys and the absence of personal data columns, run the whole load twice and compare table hashes (idempotency, stable surrogate keys), and check that deleting a fact row makes the validation fail until the facts are reloaded.
