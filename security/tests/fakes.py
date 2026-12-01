"""In-memory stand-in for the few boto3 calls used by backup, restore and retention."""
from __future__ import annotations

import datetime
import shutil
from pathlib import Path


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
        yield {"Contents": [{"Key": k, "Size": len(self._store[k]), "LastModified": datetime.datetime(2026, 1, 1)}
                            for k in keys]}


class FakeS3:
    def __init__(self):
        self.store: dict[str, bytes] = {}
        self.deleted: list[str] = []

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.store[Key] = Body if isinstance(Body, bytes) else Body.encode()

    def get_object(self, Bucket, Key):
        return {"Body": _Body(self.store[Key])}

    def upload_file(self, Filename, Bucket, Key, **kwargs):
        self.store[Key] = Path(Filename).read_bytes()

    def download_file(self, Bucket, Key, Filename, **kwargs):
        Path(Filename).write_bytes(self.store[Key])

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return _Paginator(self.store)

    def delete_objects(self, Bucket, Delete):
        for item in Delete["Objects"]:
            self.store.pop(item["Key"], None)
            self.deleted.append(item["Key"])

    def put_many(self, *keys: str, body: bytes = b"x") -> None:
        for key in keys:
            self.store[key] = body
