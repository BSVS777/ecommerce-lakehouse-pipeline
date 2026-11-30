from dataclasses import replace

import pytest

from dataset import build_all
from loaders import MONGO_COLLECTIONS, load_mongo

ALL_TABLES = {
    "categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos",
    "catalogo", "resenas", "mensajerias", "envios",
}


@pytest.fixture(scope="module")
def dataset(small_config):
    return build_all(small_config)


def test_build_all_contains_every_store(dataset):
    assert set(dataset) == ALL_TABLES
    assert all(dataset[name] for name in ALL_TABLES)


def test_same_seed_gives_identical_datasets(small_config, dataset):
    assert build_all(small_config) == dataset


def test_different_seed_gives_different_datasets(small_config, dataset):
    other = build_all(replace(small_config, seed=small_config.seed + 1))
    for name in ("pedidos", "catalogo", "resenas", "envios"):
        assert other[name] != dataset[name]


class FakeCollection:
    def __init__(self):
        self.docs = {}
        self.indexes = []

    def bulk_write(self, operations, ordered=False):
        for op in operations:
            assert op._upsert is True
            self.docs[op._filter["_id"]] = op._doc

    def create_index(self, key):
        self.indexes.append(key)


class FakeDb(dict):
    def __missing__(self, name):
        self[name] = FakeCollection()
        return self[name]


def test_mongo_load_is_an_idempotent_upsert_by_id(dataset):
    db = FakeDb()
    first = load_mongo(db, dataset)
    second = load_mongo(db, dataset)
    assert first == second == {name: len(dataset[name]) for name in MONGO_COLLECTIONS}
    assert len(db["catalogo"].docs) == len(dataset["catalogo"])
    assert len(db["resenas"].docs) == len(dataset["resenas"])
