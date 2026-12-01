"""Keyed pseudonymization of buyer identifiers in the curated and rejected zones (D-32)."""
import hashlib
import hmac
import io

import pandas as pd
import pytest

from quality import pseudonym
from quality import run as quality_run

from .conftest import comprador, evento, pedido, resena
from .test_run import RUN_DATE, put_raw, seed

KEY = b"unit-test-key"


def reference(value, key=KEY):
    return hmac.new(key, f"comprador:{value}".encode(), hashlib.sha256).hexdigest()


def test_pseudonym_is_hmac_sha256_of_the_namespaced_identifier():
    assert pseudonym.pseudonym(10, KEY) == reference(10)
    assert len(pseudonym.pseudonym(10, KEY)) == 64


def test_same_buyer_gets_the_same_pseudonym_whatever_the_type():
    assert pseudonym.pseudonym(10, KEY) == pseudonym.pseudonym("10", KEY) == pseudonym.pseudonym(10.0, KEY)


def test_a_different_key_gives_unrelated_pseudonyms():
    assert pseudonym.pseudonym(10, KEY) != pseudonym.pseudonym(10, b"another-key")


def test_different_buyers_get_different_pseudonyms():
    assert len({pseudonym.pseudonym(i, KEY) for i in range(1000)}) == 1000


def test_missing_values_stay_missing():
    assert pseudonym.pseudonym(None, KEY) is None
    assert pseudonym.pseudonym(pd.NA, KEY) is None
    assert pseudonym.pseudonym(float("nan"), KEY) is None


def test_the_key_must_come_from_the_environment():
    with pytest.raises(KeyError, match="PSEUDONYM_KEY"):
        pseudonym.get_key({})
    with pytest.raises(KeyError, match="PSEUDONYM_KEY"):
        pseudonym.get_key({"PSEUDONYM_KEY": ""})
    assert pseudonym.get_key({"PSEUDONYM_KEY": "abc"}) == b"abc"


def test_buyers_lose_every_direct_identifier():
    df = pd.DataFrame([
        {"id": 1, "nombre": "Ana", "correo": "ana@example.com", "direccion": "Calle 1", "provincia": "Heredia",
         "created_at": "t", "updated_at": "t", "flag_correo_invalido": False},
    ])
    out = pseudonym.apply(df, "compradores", KEY)
    assert not {"id", "nombre", "correo", "direccion"} & set(out.columns)
    assert out["comprador_hash"].tolist() == [reference(1)]
    assert out["provincia"].tolist() == ["Heredia"]  # province is kept: coarse geography for analysis
    assert "flag_correo_invalido" in out.columns


@pytest.mark.parametrize("entity", ["pedidos", "resenas", "clickstream"])
def test_buyer_foreign_keys_become_pseudonyms(entity):
    df = pd.DataFrame([{"x": 1, "comprador_id": 10}, {"x": 2, "comprador_id": pd.NA}])
    out = pseudonym.apply(df, entity, KEY)
    assert "comprador_id" not in out.columns
    assert out["comprador_hash"].tolist()[0] == reference(10)
    assert pd.isna(out["comprador_hash"].iloc[1])
    assert out["x"].tolist() == [1, 2]


def test_entities_without_buyer_data_are_returned_unchanged():
    df = pd.DataFrame([{"id": 1, "nombre": "Ropa"}])
    assert pseudonym.apply(df, "categorias", KEY).equals(df)
    assert pseudonym.apply(df, "vendedores", KEY).equals(df)


def test_the_input_frame_is_not_modified():
    df = pd.DataFrame([{"x": 1, "comprador_id": 10}])
    pseudonym.apply(df, "pedidos", KEY)
    assert "comprador_id" in df.columns


# --- through the whole stage ---------------------------------------------------------------------


def read(s3, key):
    return pd.read_parquet(io.BytesIO(s3.store[key]))


def test_run_writes_no_buyer_identifier_to_curated_or_rejected(fake_s3, monkeypatch):
    monkeypatch.setenv("PSEUDONYM_KEY", KEY.decode())
    seed(fake_s3)
    quality_run.run(fake_s3, run_date=RUN_DATE)

    compradores = read(fake_s3, "curated/compradores/part-0000.parquet")
    assert not {"id", "nombre", "correo", "direccion"} & set(compradores.columns)
    assert sorted(compradores["comprador_hash"]) == sorted([reference(1), reference(2)])
    pedidos = read(fake_s3, "curated/pedidos/fecha=2026-11-02/part-0000.parquet")
    assert "comprador_id" not in pedidos.columns and set(pedidos["comprador_hash"]) == {reference(10)}
    # the rejected order carries the pseudonym too
    assert read(fake_s3, "rejected/pedidos/fecha=2026-11-30/part-0000.parquet")["comprador_hash"].tolist() == [reference(10)]
    for entity in ("resenas", "clickstream"):
        keys = [k for k in fake_s3.store if k.startswith(f"curated/{entity}/")]
        assert keys and all("comprador_id" not in read(fake_s3, k).columns for k in keys)

    for key, body in fake_s3.store.items():
        if key.startswith(("curated/", "rejected/")):
            assert b"example.com" not in body and b"ana@" not in body and b"Calle 1" not in body, key


def test_run_without_a_key_fails_instead_of_writing_unprotected_data(fake_s3, monkeypatch):
    monkeypatch.delenv("PSEUDONYM_KEY", raising=False)
    seed(fake_s3)
    with pytest.raises(KeyError, match="PSEUDONYM_KEY"):
        quality_run.run(fake_s3, run_date=RUN_DATE)
    assert not [k for k in fake_s3.store if k.startswith("curated/")]


def test_rules_still_see_the_original_values(fake_s3, monkeypatch):
    """Pseudonymization happens when writing: R06 (invalid email) and R10 (comprador_id required) still work."""
    monkeypatch.setenv("PSEUDONYM_KEY", KEY.decode())
    put_raw(fake_s3, "postgres", "compradores", [comprador(1), comprador(2, correo="bad")])
    put_raw(fake_s3, "postgres", "pedidos", [pedido(1), pedido(2, comprador_id=None)])
    report = quality_run.run(fake_s3, run_date=RUN_DATE, entities=["compradores", "pedidos"])
    assert report["entities"]["compradores"]["rows_flagged"] == 1
    assert report["entities"]["pedidos"]["rows_rejected"] == 1
    assert read(fake_s3, "curated/compradores/part-0000.parquet")["flag_correo_invalido"].sum() == 1
