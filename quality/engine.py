"""Pure processing of one entity: typed -> consolidated -> validated.

No I/O here: the function takes a raw DataFrame and returns the curated and
rejected frames plus per-rule counts, which makes it deterministic and easy to
test. Reading raw and writing the zones lives in `lake.py` / `run.py`.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable

import pandas as pd

from . import rules as _rules  # noqa: F401  (importing registers the rules)
from .entities import ENTITIES, normalize_types
from .registry import CONSOLIDATE, CORRECT, FLAG, REJECT, VALIDATE, rules_for


@dataclass
class Context:
    """What a rule may look at besides its own frame: the accepted rows of
    entities processed earlier (for referential checks)."""

    curated: dict = field(default_factory=dict)
    loader: Callable[[str], pd.DataFrame] | None = None  # fetches a reference from the curated zone
    entity: str | None = None

    def get(self, name: str) -> pd.DataFrame:
        if name not in self.curated and self.loader is not None:
            self.curated[name] = self.loader(name)
        if name not in self.curated:
            raise LookupError(f"curated '{name}' is needed as a reference but is not available; process it first")
        return self.curated[name]

    def for_entity(self, entity: str) -> "Context":
        return replace(self, entity=entity)  # shares the same `curated` dict


@dataclass
class EntityResult:
    curated: pd.DataFrame
    rejected: pd.DataFrame
    rows_read: int
    rows_consolidated: int
    rule_counts: dict  # rule id -> rows affected

    def count_by_action(self, entity: str, action: str) -> int:
        return sum(self.rule_counts[r.id] for r in rules_for(entity, VALIDATE) if r.action == action)


def _as_mask(result, df: pd.DataFrame) -> pd.Series:
    return pd.Series(result, index=df.index).fillna(False).astype(bool)


def process_entity(raw: pd.DataFrame, entity: str, ctx: Context | None = None) -> EntityResult:
    spec = ENTITIES[entity]
    ctx = (ctx or Context()).for_entity(entity)

    df = raw.copy().reset_index(drop=True)
    if "_raw_seq" not in df:
        df["_raw_seq"] = range(len(df))
    if "_raw_object" not in df:
        df["_raw_object"] = ""
    df = normalize_types(df, spec)
    rows_read = len(df)
    counts: dict[str, int] = {}

    for r in rules_for(entity, CONSOLIDATE):
        drop = _as_mask(r.fn(df, ctx), df)
        counts[r.id] = int(drop.sum())
        df = df[~drop]
    rows_consolidated = len(df)

    df = df.copy()
    rejected_parts = []
    for r in rules_for(entity, VALIDATE):
        mask = _as_mask(r.fn(df, ctx), df)  # correct/flag rules also modify `df` in place
        counts[r.id] = int(mask.sum())
        if r.action == REJECT and mask.any():
            rejected_parts.append(df[mask].assign(rule_id=r.id, motivo=r.motivo))
            df = df[~mask].copy()

    curated = df.sort_values(list(spec.key), kind="stable").drop(columns=["_raw_seq", "_raw_object"])
    return EntityResult(curated.reset_index(drop=True), _finish_rejected(rejected_parts), rows_read, rows_consolidated, counts)


def _finish_rejected(parts: list[pd.DataFrame]) -> pd.DataFrame:
    if not parts:
        return pd.DataFrame()
    rejected = pd.concat(parts).sort_values("_raw_seq", kind="stable")
    rejected = rejected.rename(columns={"_raw_object": "raw_object"}).drop(columns=["_raw_seq"])
    first = [c for c in rejected.columns if c not in ("rule_id", "motivo", "raw_object")]
    return rejected[first + ["rule_id", "motivo", "raw_object"]].reset_index(drop=True)


def partition_dates(entity: str, curated: pd.DataFrame, ctx: Context) -> pd.Series:
    """Business date (YYYY-MM-DD) of each curated row: the `fecha=` partition."""
    spec = ENTITIES[entity]
    if spec.partition_col:
        return curated[spec.partition_col].dt.strftime("%Y-%m-%d")
    parent, foreign_key, date_column = spec.partition_via
    reference = ctx.get(parent).set_index("id")[date_column].dt.strftime("%Y-%m-%d")
    return curated[foreign_key].map(reference)
