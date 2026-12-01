"""Each role connects for real and must do what it needs and nothing else (least privilege).
A denied action is asserted as the PostgreSQL error, not as an absent row."""
import hashlib

import psycopg2
import psycopg2.errors
import pymongo
import pytest

from security import roles

pytestmark = pytest.mark.integration

OLTP_TABLES = ["categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos"]


def scalar(connection, sql, params=None):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()[0]


def denied(connection, sql):
    """The statement must fail with `permission denied`."""
    with connection.cursor() as cur:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(sql)


# --- nifi_ingest: read-only extraction of the OLTP tables -------------------------------------------

def test_nifi_ingest_reads_every_oltp_table(role_connect):
    conn = role_connect("nifi_ingest", "marketplace")
    for table in OLTP_TABLES:
        assert scalar(conn, f"SELECT count(*) FROM public.{table}") > 0, table


def test_nifi_ingest_cannot_write(role_connect):
    conn = role_connect("nifi_ingest", "marketplace")
    denied(conn, "UPDATE public.pedidos SET monto = monto WHERE id = 1")
    denied(conn, "DELETE FROM public.pagos WHERE id = 1")
    denied(conn, "INSERT INTO public.categorias (id, nombre, created_at, updated_at) VALUES (9999, 'x', now(), now())")
    denied(conn, "TRUNCATE public.pedidos")


def test_nifi_ingest_cannot_create_objects_or_reach_the_warehouse(role_connect):
    conn = role_connect("nifi_ingest", "marketplace")
    denied(conn, "CREATE TABLE public.intruso (id int)")
    with pytest.raises(psycopg2.OperationalError, match="permission denied"):
        role_connect("nifi_ingest", "dw")


# --- soporte: masked buyer data only ------------------------------------------------------------------

def test_soporte_reads_the_masked_view_but_not_the_base_table(role_connect):
    conn = role_connect("soporte", "marketplace")
    assert scalar(conn, "SELECT count(*) FROM seguridad.v_compradores_enmascarado") > 0
    denied(conn, "SELECT correo FROM public.compradores LIMIT 1")
    denied(conn, "SELECT direccion FROM public.compradores LIMIT 1")
    denied(conn, "SELECT * FROM public.vendedores LIMIT 1")


def test_soporte_cannot_write_and_cannot_reach_the_warehouse(role_connect):
    conn = role_connect("soporte", "marketplace")
    denied(conn, "UPDATE seguridad.v_compradores_enmascarado SET provincia = 'x'")
    denied(conn, "CREATE TABLE seguridad.intruso (id int)")
    with pytest.raises(psycopg2.OperationalError, match="permission denied"):
        role_connect("soporte", "dw")


def test_masked_view_hides_name_email_and_street_address(role_connect, admin):
    support = role_connect("soporte", "marketplace")
    with support.cursor() as cur:
        cur.execute("SELECT id, nombre_enmascarado, correo_enmascarado, provincia FROM seguridad.v_compradores_enmascarado ORDER BY id")
        masked = cur.fetchall()
    with admin("marketplace").cursor() as cur:
        cur.execute("SELECT id, nombre, correo, direccion, provincia FROM public.compradores ORDER BY id")
        original = {row[0]: row for row in cur.fetchall()}
    assert len(masked) == len(original)
    for buyer_id, name, email, province in masked:
        _, real_name, real_email, real_address, real_province = original[buyer_id]
        assert province == real_province  # province is kept: the only geography analysts need
        assert real_name not in name and real_email not in email
        assert "***" in name and "***" in email
        assert real_name.split()[0][0] == name[0]  # initials survive
        # nothing of the street address (before the province) is exposed anywhere in the row
        street = real_address.rsplit(",", 1)[0]
        assert street not in name + email + province


def test_masked_view_never_exposes_a_raw_email_even_when_malformed(role_connect, admin):
    """Invalid emails exist on purpose (quality rule R06): a mask that regex-replaces only
    well-formed addresses would leak them."""
    support = role_connect("soporte", "marketplace")
    with admin("marketplace").cursor() as cur:
        cur.execute("SELECT id, correo FROM public.compradores WHERE correo !~ '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'")
        malformed = cur.fetchall()
    assert malformed, "the generators inject malformed emails"
    for buyer_id, correo in malformed:
        masked = scalar(support, "SELECT correo_enmascarado FROM seguridad.v_compradores_enmascarado WHERE id = %s", (buyer_id,))
        assert correo.split("@")[0] not in masked


def test_masked_email_keeps_the_first_letter_and_the_domain(role_connect):
    conn = role_connect("soporte", "marketplace")
    with conn.cursor() as cur:
        cur.execute("SELECT correo_enmascarado FROM seguridad.v_compradores_enmascarado WHERE id = 1")
        assert cur.fetchone()[0] == "c***@example.com"


def test_support_order_view_has_no_buyer_identity_beyond_the_key(role_connect):
    conn = role_connect("soporte", "marketplace")
    with conn.cursor() as cur:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'seguridad' AND table_name = 'v_pedidos_soporte'")
        columns = {row[0] for row in cur.fetchall()}
    assert {"pedido_id", "comprador_id", "monto", "metodo_pago", "estado_pago"} <= columns
    assert not {"correo", "nombre", "direccion"} & columns


# --- bi_lector: read-only warehouse -------------------------------------------------------------------

@pytest.fixture(scope="module")
def warehouse(admin):
    """The star schema must be loaded (`docker compose run --rm dw`); the tests are skipped otherwise."""
    exists = scalar(admin("dw"), "SELECT to_regclass('dw.fact_despachos') IS NOT NULL")
    if not exists:
        pytest.skip("warehouse not loaded: run `docker compose run --rm dw` first")


def test_bi_lector_reads_dimensions_facts_and_cube(role_connect, warehouse):
    conn = role_connect("bi_lector", "dw")
    for relation in ("dw.dim_producto", "dw.fact_despachos", "dw.fact_actividad_producto"):
        assert scalar(conn, f"SELECT count(*) FROM {relation}") > 0, relation
    cube = scalar(conn, "SELECT to_regclass('dw.v_cubo_ventas_rollup') IS NOT NULL")
    if cube:
        assert scalar(conn, "SELECT count(*) FROM dw.v_cubo_ventas_rollup") > 0


def test_bi_lector_cannot_write_or_create(role_connect, warehouse):
    conn = role_connect("bi_lector", "dw")
    denied(conn, "DELETE FROM dw.fact_despachos")
    denied(conn, "UPDATE dw.dim_canal SET canal = canal")
    denied(conn, "INSERT INTO dw.dim_canal (canal) VALUES ('x')")
    denied(conn, "CREATE TABLE dw.intruso (id int)")
    denied(conn, "CREATE TABLE public.intruso (id int)")


def test_bi_lector_cannot_reach_the_oltp_database(role_connect):
    with pytest.raises(psycopg2.OperationalError, match="permission denied"):
        role_connect("bi_lector", "marketplace")


def test_tables_created_later_by_the_etl_are_readable_by_bi_lector(admin, role_connect, warehouse):
    """Default privileges: a new warehouse table is readable by the BI role without a new grant."""
    owner = admin("dw")
    with owner.cursor() as cur:
        cur.execute("SET ROLE dw")
        cur.execute("DROP TABLE IF EXISTS dw.tmp_privilege_probe")
        cur.execute("CREATE TABLE dw.tmp_privilege_probe (x int)")
        cur.execute("RESET ROLE")
    try:
        assert scalar(role_connect("bi_lector", "dw"), "SELECT count(*) FROM dw.tmp_privilege_probe") == 0
    finally:
        with owner.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS dw.tmp_privilege_probe")


# --- respaldo: read-only everywhere (for pg_dump) -------------------------------------------------------

def test_respaldo_reads_both_databases_and_cannot_write(role_connect, warehouse):
    marketplace = role_connect("respaldo", "marketplace")
    assert scalar(marketplace, "SELECT count(*) FROM public.compradores") > 0
    denied(marketplace, "DELETE FROM public.compradores")
    dw = role_connect("respaldo", "dw")
    assert scalar(dw, "SELECT count(*) FROM dw.fact_despachos") > 0
    denied(dw, "DELETE FROM dw.fact_despachos")


def test_respaldo_cannot_reach_the_application_databases(role_connect):
    for database in ("airflow", "metabase"):
        with pytest.raises(psycopg2.OperationalError, match="permission denied"):
            role_connect("respaldo", database)


# --- PUBLIC defaults ---------------------------------------------------------------------------------

def test_a_new_role_without_grants_cannot_connect_to_any_database(admin):
    """CONNECT was revoked from PUBLIC: a role nobody granted anything to gets nothing."""
    root = admin("postgres")
    with root.cursor() as cur:
        cur.execute("DROP ROLE IF EXISTS prueba_sin_permisos")
        cur.execute("CREATE ROLE prueba_sin_permisos LOGIN PASSWORD 'x'")
    try:
        for database in ("marketplace", "dw", "airflow", "metabase"):
            with pytest.raises(psycopg2.OperationalError, match="permission denied"):
                from .conftest import pg_connect
                pg_connect("prueba_sin_permisos", "x", database)
    finally:
        with root.cursor() as cur:
            cur.execute("DROP ROLE prueba_sin_permisos")


def test_the_public_schema_is_closed_to_public(admin):
    for database in ("marketplace", "dw"):
        acl = scalar(admin(database), "SELECT nspacl::text FROM pg_namespace WHERE nspname = 'public'") or ""
        entries = acl.strip("{}").split(",")
        assert not [e for e in entries if e.startswith("=")], (database, acl)  # "=U/..." is the PUBLIC entry


# --- idempotency ----------------------------------------------------------------------------------------

def acl_fingerprint(admin):
    parts = []
    for database in ("marketplace", "dw"):
        with admin(database).cursor() as cur:
            cur.execute(
                "SELECT n.nspname, c.relname, c.relacl::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname IN ('public', 'seguridad', 'dw') AND c.relkind IN ('r', 'v', 'm') ORDER BY 1, 2"
            )
            parts.append(repr(cur.fetchall()))
    with admin("postgres").cursor() as cur:
        cur.execute("SELECT datname, datacl::text FROM pg_database WHERE datname IN ('marketplace', 'dw', 'airflow', 'metabase') ORDER BY 1")
        parts.append(repr(cur.fetchall()))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def test_applying_the_roles_twice_changes_nothing(admin, warehouse):
    import os

    roles.apply(os.environ, log=lambda message: None)
    first = acl_fingerprint(admin)
    roles.apply(os.environ, log=lambda message: None)
    assert acl_fingerprint(admin) == first


# --- MongoDB read-only user ----------------------------------------------------------------------------

def mongo_client(user, password):
    import os

    return pymongo.MongoClient(
        host=os.environ.get("MONGO_HOST", "mongo"), username=user, password=password,
        authSource="admin", serverSelectionTimeoutMS=5000,
    )


def test_mongo_reader_reads_but_cannot_write():
    import os

    client = mongo_client(roles.MONGO_READER, os.environ.get("MONGO_READER_PASSWORD", "mongo_lector_dev"))
    database = client["marketplace"]
    assert database["catalogo"].count_documents({}) > 0
    with pytest.raises(pymongo.errors.OperationFailure, match="not authorized"):
        database["catalogo"].insert_one({"intruso": True})
    with pytest.raises(pymongo.errors.OperationFailure, match="not authorized"):
        database["catalogo"].delete_many({})
