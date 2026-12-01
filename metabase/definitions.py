"""Versioned dashboard definitions: `dashboard/dashboard.json` (filters and layout) and
`dashboard/cards/<NN>_<key>.json` + `.sql` (one native SQL question each).

Everything the provisioning creates comes from these files, so the dashboard can be reviewed
in git, rebuilt from scratch and re-applied without drift. The module is pure (no network).

Template variables of the SQL are Metabase text variables (`{{categoria}}`) inside optional
clauses (`[[AND p.categoria = {{categoria}}]]`): a clause only applies when its filter has a value.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

DASHBOARD_DIR = Path(__file__).resolve().parent / "dashboard"
CARDS_DIR = DASHBOARD_DIR / "cards"

_OPTIONAL = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)
_VARIABLE = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_COMMENT = re.compile(r"--[^\n]*")
_CTE = re.compile(r"(?:\bWITH\b|,)\s*(\w+)\s+AS\s*\(", re.IGNORECASE)
_RELATION = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)?)(?!\w)(?!\s*\()", re.IGNORECASE)


@dataclass
class Definitions:
    dashboard: dict
    cards: dict = field(default_factory=dict)  # key -> card (JSON fields plus "sql")

    def layout_card_keys(self) -> list[str]:
        """Keys of the cards shown on the dashboard, in layout order."""
        return [item["card"] for item in self.dashboard["layout"] if item["type"] == "card"]

    def mappings(self) -> list[dict]:
        """One filter -> card variable mapping per variable of every card on the dashboard."""
        return [
            {"parameter_id": variable, "card_key": key, "variable": variable}
            for key in self.layout_card_keys()
            for variable in self.cards[key]["variables"]
        ]


def is_values_card(card: dict) -> bool:
    return card.get("role") == "values"


def load(directory: Path = DASHBOARD_DIR) -> Definitions:
    dashboard = json.loads((directory / "dashboard.json").read_text(encoding="utf-8"))
    cards: dict[str, dict] = {}
    for path in sorted((directory / "cards").glob("*.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        card["sql"] = path.with_suffix(".sql").read_text(encoding="utf-8").strip() + "\n"
        card.setdefault("role", "chart")
        card.setdefault("variables", [])
        card.setdefault("visualization_settings", {})
        if card["key"] in cards:
            raise ValueError(f"duplicate card key {card['key']!r} in {path.name}")
        cards[card["key"]] = card
    return Definitions(dashboard=dashboard, cards=cards)


def variables(sql: str) -> set[str]:
    """Names of the `{{variable}}` placeholders used by a native query."""
    return set(_VARIABLE.findall(sql))


def relations(sql: str) -> set[str]:
    """Schema-qualified tables and views a query reads (CTE names and functions excluded)."""
    sql = _COMMENT.sub("", sql)
    ctes = {name.lower() for name in _CTE.findall(sql)}
    found = {name for name in _RELATION.findall(sql) if name.lower() not in ctes}
    return {name.lower() for name in found}


def _literal(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def render_sql(sql: str, values: dict) -> str:
    """Resolve the optional clauses like Metabase does: keep `[[...]]` only when every variable
    inside has a value (quoted as a text literal), drop it otherwise."""

    def clause(match: re.Match) -> str:
        names = _VARIABLE.findall(match.group(1))
        if any(values.get(name) in (None, "") for name in names):
            return ""
        return _VARIABLE.sub(lambda m: _literal(values[m.group(1)]), match.group(1))

    return _OPTIONAL.sub(clause, sql)
