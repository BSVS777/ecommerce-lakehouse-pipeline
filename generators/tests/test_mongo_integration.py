"""Idempotent load against a real MongoDB (runs inside compose, skipped elsewhere)."""
import os
import uuid

import pytest

pymongo = pytest.importorskip("pymongo")

from dataset import build_all  # noqa: E402
from loaders import connect_mongo, load_mongo  # noqa: E402


@pytest.fixture()
def scratch_db():
    if not os.getenv("MONGO_HOST"):
        pytest.skip("no MongoDB configured (MONGO_HOST unset)")
    client = connect_mongo()
    try:
        client.admin.command("ping")
    except pymongo.errors.PyMongoError as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"MongoDB unreachable: {exc}")
    name = f"test_{uuid.uuid4().hex[:8]}"
    yield client[name]
    client.drop_database(name)
    client.close()


def test_loading_twice_does_not_duplicate_documents(scratch_db, small_config):
    data = build_all(small_config)
    load_mongo(scratch_db, data)
    load_mongo(scratch_db, data)
    assert scratch_db["catalogo"].count_documents({}) == len(data["catalogo"])
    assert scratch_db["resenas"].count_documents({}) == len(data["resenas"])
