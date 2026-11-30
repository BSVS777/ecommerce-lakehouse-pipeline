"""The quality rules. To add one: write a function and put `@rule(...)` above it.

    @rule("R12", "pedidos", REJECT,
          description="Pedido cancelado sin pago",        # shown in docs and the report
          motivo="Pedido cancelado")                      # stored with every rejected row
    def pedido_cancelado(df, ctx):
        return df["estado"] == "cancelado"                # True = rule fires for that row

Step by step, with a correct/flag example, in docs/quality-rules.md.

Contract: `df` holds the typed rows of the entity still alive at that point;
return a boolean Series aligned to `df.index`. A `correct` or `flag` rule must
also change `df` itself (values or a new column). Rules run in id order and a
row is rejected once, by the first reject rule that fires.
"""
import re

from .entities import ENTITIES
from .registry import CONSOLIDATE, CORRECT, FLAG, REJECT, rule

CANALES = ("web", "app")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@rule("R01", "clickstream", REJECT,
      description="event_id repetido: se conserva la primera aparición (Kafka entrega al menos una vez)",
      motivo="Evento duplicado: event_id ya recibido")
def evento_duplicado(df, ctx):
    return df.duplicated("event_id", keep="first")


@rule("R02", "pedidos", REJECT,
      description="monto <= 0",
      motivo="Monto menor o igual a cero")
def monto_positivo(df, ctx):
    return df["monto"] <= 0


@rule("R03", "resenas", REJECT,
      description="puntaje fuera del rango 1..5",
      motivo="Puntaje fuera del rango 1 a 5")
def puntaje_en_rango(df, ctx):
    return (df["puntaje"] < 1) | (df["puntaje"] > 5)


@rule("R04", "envios", REJECT,
      description="fecha_entrega anterior a fecha_despacho",
      motivo="Fecha de entrega anterior a la fecha de despacho")
def entrega_despues_de_despacho(df, ctx):
    return df["fecha_entrega"] < df["fecha_despacho"]


@rule("R05", ("pedidos", "clickstream"), CORRECT,
      description="canal con espacios o mayúsculas ('WEB ') se normaliza a web | app")
def normalizar_canal(df, ctx):
    original = df["canal"]
    fixed = original.str.strip().str.lower()
    fixable = fixed.isin(CANALES)  # unknown values are left as they are and rejected by R11
    changed = fixable & (fixed != original)
    df["canal"] = fixed.where(fixable, original)
    return changed


@rule("R06", "compradores", FLAG,
      description="correo con formato inválido: la fila se conserva con flag_correo_invalido = true")
def correo_invalido(df, ctx):
    invalid = ~df["correo"].fillna("").str.match(EMAIL)
    df["flag_correo_invalido"] = invalid
    return invalid


@rule("R07", "resenas", REJECT,
      description="producto_id inexistente en productos",
      motivo="Reseña de un producto que no existe")
def producto_existente(df, ctx):
    return df["producto_id"].notna() & ~df["producto_id"].isin(ctx.get("productos")["id"])


_VERSIONED = tuple(name for name, spec in ENTITIES.items() if name != "clickstream")


@rule("R08", _VERSIONED, CORRECT, stage=CONSOLIDATE,
      description="varias versiones de la misma clave (incremental, snapshots): se conserva la más reciente")
def conservar_ultima_version(df, ctx):
    spec = ENTITIES[ctx.entity]
    order = [c for c in (spec.version, "_raw_seq") if c]
    ordered = df.sort_values(order, kind="stable", na_position="first")
    return ordered.duplicated(list(spec.key), keep="last").reindex(df.index)


@rule("R09", ("detalle_pedido", "pagos", "envios"), REJECT,
      description="pedido_id de un pedido rechazado o inexistente (hijos de un padre rechazado)",
      motivo="El pedido asociado fue rechazado o no existe")
def pedido_padre_valido(df, ctx):
    return df["pedido_id"].notna() & ~df["pedido_id"].isin(ctx.get("pedidos")["id"])


@rule("R10", ("pedidos", "resenas", "envios", "clickstream"), REJECT,
      description="campo obligatorio vacío o no interpretable (ver `required` en entities.py)",
      motivo="Campo obligatorio vacío o con formato inválido")
def campos_obligatorios(df, ctx):
    return df[list(ENTITIES[ctx.entity].required)].isna().any(axis=1)


@rule("R11", ("pedidos", "clickstream"), REJECT,
      description="canal distinto de web | app después de normalizar",
      motivo="Canal desconocido (se esperaba web o app)")
def canal_conocido(df, ctx):
    return ~df["canal"].isin(CANALES)
