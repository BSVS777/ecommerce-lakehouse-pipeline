-- OLTP schema of the marketplace source system. Idempotent: safe to re-run.
-- All timestamps are UTC. Every table carries created_at / updated_at so NiFi
-- can extract incrementally with a max-value column.

CREATE TABLE IF NOT EXISTS categorias (
    id          INTEGER PRIMARY KEY,
    nombre      TEXT NOT NULL UNIQUE,
    created_at  TIMESTAMP NOT NULL,
    updated_at  TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS vendedores (
    id          INTEGER PRIMARY KEY,
    nombre      TEXT NOT NULL,
    correo      TEXT NOT NULL,
    provincia   TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL,
    updated_at  TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS compradores (
    id          INTEGER PRIMARY KEY,
    nombre      TEXT NOT NULL,
    correo      TEXT NOT NULL,
    direccion   TEXT NOT NULL,
    provincia   TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL,
    updated_at  TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS productos (
    id            INTEGER PRIMARY KEY,
    vendedor_id   INTEGER NOT NULL REFERENCES vendedores (id),
    categoria_id  INTEGER NOT NULL REFERENCES categorias (id),
    nombre        TEXT NOT NULL,
    precio        NUMERIC(12, 2) NOT NULL,
    activo        BOOLEAN NOT NULL,
    created_at    TIMESTAMP NOT NULL,
    updated_at    TIMESTAMP NOT NULL
);

-- No CHECK on monto / canal: the quality stage must be able to reject bad rows
-- that a real source system would also let through.
CREATE TABLE IF NOT EXISTS pedidos (
    id            INTEGER PRIMARY KEY,
    comprador_id  INTEGER NOT NULL REFERENCES compradores (id),
    vendedor_id   INTEGER NOT NULL REFERENCES vendedores (id),
    canal         TEXT NOT NULL,
    estado        TEXT NOT NULL,
    monto         NUMERIC(12, 2) NOT NULL,
    fecha_pedido  TIMESTAMP NOT NULL,
    created_at    TIMESTAMP NOT NULL,
    updated_at    TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS detalle_pedido (
    id               INTEGER PRIMARY KEY,
    pedido_id        INTEGER NOT NULL REFERENCES pedidos (id),
    producto_id      INTEGER NOT NULL REFERENCES productos (id),
    cantidad         INTEGER NOT NULL,
    precio_unitario  NUMERIC(12, 2) NOT NULL,
    subtotal         NUMERIC(12, 2) NOT NULL,
    created_at       TIMESTAMP NOT NULL,
    updated_at       TIMESTAMP NOT NULL
);

-- Payments store method and status only; never card numbers or credentials.
CREATE TABLE IF NOT EXISTS pagos (
    id          INTEGER PRIMARY KEY,
    pedido_id   INTEGER NOT NULL REFERENCES pedidos (id),
    metodo      TEXT NOT NULL,
    estado      TEXT NOT NULL,
    monto       NUMERIC(12, 2) NOT NULL,
    fecha_pago  TIMESTAMP,
    created_at  TIMESTAMP NOT NULL,
    updated_at  TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pedidos_updated_at ON pedidos (updated_at);
CREATE INDEX IF NOT EXISTS idx_detalle_pedido_pedido ON detalle_pedido (pedido_id);
CREATE INDEX IF NOT EXISTS idx_pagos_pedido ON pagos (pedido_id);
