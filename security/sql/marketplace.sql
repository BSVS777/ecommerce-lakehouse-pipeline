-- Privileges and masked views of the OLTP database `marketplace`.
-- Applied by security/roles.py as the administrator once the tables exist (generators).
-- Idempotent: every grant starts from a clean slate for the roles it manages, and the
-- views are dropped and recreated in the same transaction.

-- No schema or table privilege for PUBLIC (PostgreSQL 16 already withholds CREATE; USAGE goes too).
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM nifi_ingest, soporte, bi_lector, respaldo;

-- --- nifi_ingest: SELECT on the seven tables NiFi extracts, nothing else ------------------------------
GRANT USAGE ON SCHEMA public TO nifi_ingest;
GRANT SELECT ON public.categorias, public.vendedores, public.compradores, public.productos,
                public.pedidos, public.detalle_pedido, public.pagos TO nifi_ingest;

-- --- soporte: masked buyer data and order status, no base table ---------------------------------------
CREATE SCHEMA IF NOT EXISTS seguridad AUTHORIZATION marketplace;
REVOKE ALL ON SCHEMA seguridad FROM PUBLIC;
REVOKE ALL ON SCHEMA seguridad FROM soporte;

SET ROLE marketplace;

DROP VIEW IF EXISTS seguridad.v_compradores_enmascarado;
DROP VIEW IF EXISTS seguridad.v_pedidos_soporte;

-- Name: initial of every word. Email: first letter + domain (everything after the last @; a value
-- without @ is fully hidden, so malformed addresses never leak). Address: only the province.
-- There is no phone column in the source system; a phone would keep its last four digits.
CREATE VIEW seguridad.v_compradores_enmascarado WITH (security_barrier = true) AS
SELECT
    c.id,
    regexp_replace(c.nombre, '(\S)\S*', '\1***', 'g') AS nombre_enmascarado,
    CASE
        WHEN position('@' IN c.correo) > 0 THEN left(c.correo, 1) || '***@' || substring(c.correo FROM '[^@]*$')
        ELSE '***'
    END AS correo_enmascarado,
    c.provincia,
    c.created_at
FROM public.compradores c;

-- Orders with the payment method and status (never card data: it is not stored).
CREATE VIEW seguridad.v_pedidos_soporte WITH (security_barrier = true) AS
SELECT
    p.id AS pedido_id,
    p.comprador_id,
    p.vendedor_id,
    p.canal,
    p.estado,
    p.monto,
    p.fecha_pedido,
    g.metodo AS metodo_pago,
    g.estado AS estado_pago
FROM public.pedidos p
LEFT JOIN public.pagos g ON g.pedido_id = p.id;

RESET ROLE;

GRANT USAGE ON SCHEMA seguridad TO soporte;
GRANT SELECT ON seguridad.v_compradores_enmascarado, seguridad.v_pedidos_soporte TO soporte;
