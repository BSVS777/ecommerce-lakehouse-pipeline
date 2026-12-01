"""Pseudonymization of buyer identifiers (docs/security.md, decision D-32).

Everything that leaves the OLTP for the curated and rejected zones replaces the buyer
identifier by a keyed HMAC-SHA256 and drops the direct identifiers (name, email, street
address). The same buyer gets the same pseudonym in every entity, so analyses can still
count and join "the same buyer" without knowing who it is. Without the secret key the
pseudonym cannot be recomputed from a buyer id (a plain hash of a small integer could be
reversed by trying every id); with the key, the controller can still answer an access or
deletion request by recomputing the pseudonym of a known buyer.

The key comes from the environment (`PSEUDONYM_KEY`, a development value in env.example).
The quality stage refuses to run without it instead of writing unprotected data.
Rules run on the original values; this module is applied only when writing.
"""
from __future__ import annotations

import hashlib
import hmac
from typing import Mapping

import pandas as pd

NAMESPACE = "comprador"
KEY_VARIABLE = "PSEUDONYM_KEY"

# Columns holding the buyer's key in other entities: replaced by `comprador_hash`.
BUYER_FOREIGN_KEYS = {"pedidos": "comprador_id", "resenas": "comprador_id", "clickstream": "comprador_id"}
# Direct identifiers of the buyers table that never reach curated (province stays: coarse geography).
BUYER_DROPPED = ("id", "nombre", "correo", "direccion")


def get_key(env: Mapping[str, str]) -> bytes:
    value = env.get(KEY_VARIABLE)
    if not value:
        raise KeyError(f"environment variable {KEY_VARIABLE} is required to pseudonymize buyer identifiers")
    return value.encode("utf-8")


def pseudonym(value, key: bytes) -> str | None:
    """HMAC-SHA256 (hex, 64 chars) of the namespaced identifier; missing stays missing."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # 10.0 and 10 are the same buyer
    return hmac.new(key, f"{NAMESPACE}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()


def apply(df: pd.DataFrame, entity: str, key: bytes) -> pd.DataFrame:
    """Copy of `df` safe to write outside the OLTP; entities without buyer data are returned as is."""
    if entity == "compradores":
        out = df.copy()
        ids = out["id"] if "id" in out.columns else pd.Series(index=out.index, dtype="object")  # empty rejected frame
        out.insert(0, "comprador_hash", ids.map(lambda v: pseudonym(v, key)))
        return out.drop(columns=[c for c in BUYER_DROPPED if c in out.columns])
    column = BUYER_FOREIGN_KEYS.get(entity)
    if column is None or column not in df.columns:
        return df
    out = df.copy()
    position = out.columns.get_loc(column)
    out.insert(position, "comprador_hash", out[column].map(lambda v: pseudonym(v, key)))
    return out.drop(columns=[column])
