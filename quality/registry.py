"""Rule registry: how a quality rule is declared and discovered.

A rule is one function plus one `@rule(...)` line (see `rules.py` and
`docs/quality-rules.md`). The function receives the entity's DataFrame and a
`Context` and returns a boolean Series (True = the rule applies to that row).
What happens to those rows depends on the action:

  reject   the rows move to the rejected zone with `rule_id` and `motivo`
  correct  the function fixes the values in place; the rows stay (and are counted)
  flag     the function adds a flag column; the rows stay (and are counted)

Rules run in id order. `stage="consolidate"` rules run first and return the
rows to drop because a newer version of the same key exists (R08).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .entities import ENTITIES

REJECT, CORRECT, FLAG = "reject", "correct", "flag"
ACTIONS = (REJECT, CORRECT, FLAG)
VALIDATE, CONSOLIDATE = "validate", "consolidate"


@dataclass(frozen=True)
class Rule:
    id: str
    entities: tuple
    action: str
    description: str
    motivo: str | None
    stage: str
    fn: Callable

    @property
    def order(self) -> int:
        return int(self.id[1:])


REGISTRY: dict[str, Rule] = {}


def rule(id: str, entities, action: str, description: str, motivo: str | None = None, stage: str = VALIDATE):
    """Decorator that registers a rule. `entities` is one name or a tuple of names."""
    entities = (entities,) if isinstance(entities, str) else tuple(entities)
    if id in REGISTRY:
        raise ValueError(f"rule {id} is already registered")
    if action not in ACTIONS:
        raise ValueError(f"rule {id}: action must be one of {ACTIONS}, got {action!r}")
    unknown = [e for e in entities if e not in ENTITIES]
    if unknown:
        raise ValueError(f"rule {id}: unknown entity {unknown}; known: {list(ENTITIES)}")
    if action == REJECT and not motivo:
        raise ValueError(f"rule {id}: a reject rule needs a motivo (the reason stored with each rejected row)")

    def decorator(fn: Callable) -> Callable:
        REGISTRY[id] = Rule(id, entities, action, description, motivo, stage, fn)
        return fn

    return decorator


def rules_for(entity: str, stage: str = VALIDATE) -> list[Rule]:
    """Rules that apply to an entity in a stage, in execution (id) order."""
    return sorted((r for r in REGISTRY.values() if entity in r.entities and r.stage == stage), key=lambda r: r.order)
