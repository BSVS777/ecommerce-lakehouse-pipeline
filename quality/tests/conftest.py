"""Shared fixtures: row factories that mimic raw JSON Lines records and an
in-memory S3 client, so the whole stage can be tested without MinIO."""
import hashlib
import os

import boto3
import pytest
from botocore.client import Config

from quality import registry


class _Body:
    def __init__(self, data: bytes):
        self._data = data

    def read(self) -> bytes:
        return self._data


class _Paginator:
    def __init__(self, store: dict):
        self._store = store

    def paginate(self, Bucket, Prefix=""):
        keys = sorted(k for k in self._store if k.startswith(Prefix))
        yield {
            "Contents": [
                {"Key": k, "Size": len(self._store[k]), "ETag": hashlib.md5(self._store[k]).hexdigest()}
                for k in keys
            ]
        }


class FakeS3:
    """The few boto3 calls used by quality.lake, backed by a dict."""

    def __init__(self):
        self.store: dict[str, bytes] = {}

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.store[Key] = Body if isinstance(Body, bytes) else Body.encode()

    def get_object(self, Bucket, Key):
        return {"Body": _Body(self.store[Key])}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return _Paginator(self.store)

    def delete_objects(self, Bucket, Delete):
        for item in Delete["Objects"]:
            self.store.pop(item["Key"], None)

    def snapshot(self, prefix="") -> dict:
        return {k: hashlib.md5(v).hexdigest() for k, v in sorted(self.store.items()) if k.startswith(prefix)}


@pytest.fixture
def fake_s3():
    return FakeS3()


@pytest.fixture(autouse=True)
def pseudonym_key(monkeypatch):
    """The stage refuses to write curated data without a pseudonymization key (D-32)."""
    monkeypatch.setenv("PSEUDONYM_KEY", "test-only-pseudonym-key")


@pytest.fixture(autouse=True)
def restore_registry():
    """A test may register extra rules; the registry is restored afterwards."""
    before = dict(registry.REGISTRY)
    yield
    registry.REGISTRY.clear()
    registry.REGISTRY.update(before)


@pytest.fixture(scope="session")
def real_s3():
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("MINIO_ENDPOINT", "http://minio:9000"),
        aws_access_key_id=os.environ.get("MINIO_ROOT_USER", "minioadmin"),
        aws_secret_access_key=os.environ.get("MINIO_ROOT_PASSWORD", "minioadmin_dev"),
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


# --- row factories (raw JSON shapes: timestamps as strings) -------------------

TS = "2026-11-02T10:00:00.000"


def pedido(id=1, **kw):
    row = dict(id=id, comprador_id=10, vendedor_id=2, canal="web", estado="entregado", monto=100.0,
               fecha_pedido=TS, created_at=TS, updated_at=TS)
    return {**row, **kw}


def detalle(id=1, pedido_id=1, **kw):
    row = dict(id=id, pedido_id=pedido_id, producto_id=1, cantidad=1, precio_unitario=100.0, subtotal=100.0,
               created_at=TS, updated_at=TS)
    return {**row, **kw}


def pago(id=1, pedido_id=1, **kw):
    row = dict(id=id, pedido_id=pedido_id, metodo="tarjeta", estado="aprobado", monto=100.0,
               fecha_pago=TS, created_at=TS, updated_at=TS)
    return {**row, **kw}


def comprador(id=1, **kw):
    row = dict(id=id, nombre="Ana", correo="ana@example.com", direccion="Calle 1", provincia="Heredia",
               created_at=TS, updated_at=TS)
    return {**row, **kw}


def resena(id=1, **kw):
    row = dict(_id=id, producto_id=1, comprador_id=10, puntaje=4, texto="ok", fecha="2026-11-02T12:00:00Z")
    return {**row, **kw}


def envio(pedido_id=1, **kw):
    row = dict(pedido_id=pedido_id, mensajeria_id=1, fecha_despacho="2026-11-02T08:00:00",
               fecha_entrega="2026-11-03T08:00:00", estado="entregado")
    return {**row, **kw}


def evento(event_id="e1", **kw):
    row = dict(event_id=event_id, session_id="s1", comprador_id=10, producto_id=1, canal="web", tipo="view",
               ts="2026-11-02T10:00:00Z")
    return {**row, **kw}
