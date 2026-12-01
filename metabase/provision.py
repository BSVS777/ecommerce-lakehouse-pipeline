"""One-shot, idempotent provisioning of Metabase through its REST API (docs/decisions.md, D-37).

    python -m metabase.provision          # what the `metabase-init` service runs

  1. wait for Metabase to be healthy
  2. first start: create the admin user (`POST /api/setup`); later starts: log in with it
  3. register the warehouse `dw` as the read-only role `bi_lector` (never the owner `dw`) and
     trigger a schema sync; an existing connection is updated, never duplicated
  4. create or update, matching by name, the collection, the questions (cards) and the dashboard
     from the versioned definitions in `metabase/dashboard/`

Re-running it creates nothing new: every object is looked up by name and updated in place, so
card, dashboard and dashcard ids stay stable. It does not need the warehouse to be loaded: the
cards run their SQL when opened, so a dashboard provisioned before the pipeline ran simply
shows data once the cube exists.
"""
from __future__ import annotations

import os
import sys
import uuid
from dataclasses import dataclass
from typing import Callable, Mapping

from metabase import definitions
from metabase.client import MetabaseClient, MetabaseError

DATABASE_NAME = "Marketplace DW"
TAG_NAMESPACE = uuid.UUID("5f0c1c2e-7a52-4f0e-9a43-2f1d6b1f0a11")


@dataclass(frozen=True)
class Config:
    url: str
    admin_email: str
    admin_password: str
    admin_first_name: str
    admin_last_name: str
    dw_host: str
    dw_port: int
    dw_name: str
    bi_user: str
    bi_password: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Config":
        return cls(
            url=env.get("MB_URL", "http://metabase:3000"),
            admin_email=env.get("MB_ADMIN_EMAIL", "admin@marketplace.local"),
            admin_password=env.get("MB_ADMIN_PASSWORD", "Marketplace2026!"),
            admin_first_name=env.get("MB_ADMIN_FIRST_NAME", "Admin"),
            admin_last_name=env.get("MB_ADMIN_LAST_NAME", "Marketplace"),
            dw_host=env.get("DW_HOST", "postgres"),
            dw_port=int(env.get("DW_PORT", "5432")),
            dw_name=env.get("DW_DB_NAME", "dw"),
            bi_user=env.get("BI_DB_USER", "bi_lector"),
            bi_password=env.get("BI_DB_PASSWORD", "bi_lector_dev"),
        )


def ensure_session(client, config: Config, log: Callable[[str], None]) -> None:
    """Create the admin user on a fresh instance, otherwise log in; leaves the session on the client."""
    properties = client.get("/api/session/properties")
    # `setup-token` stays in the properties after setup (v0.50), so `has-user-setup` decides.
    token = None if properties.get("has-user-setup") else properties.get("setup-token")
    if token:
        response = client.post("/api/setup", json={
            "token": token,
            "user": {"first_name": config.admin_first_name, "last_name": config.admin_last_name,
                     "email": config.admin_email, "password": config.admin_password},
            "prefs": {"site_name": "Marketplace Grupo 12", "site_locale": "es", "allow_tracking": False},
        })
        log(f"setup: admin user {config.admin_email} created")
    else:
        response = client.post("/api/session", json={"username": config.admin_email,
                                                       "password": config.admin_password})
        log(f"setup: already done, logged in as {config.admin_email}")
    client.session = response["id"]


def ensure_database(client, config: Config, log: Callable[[str], None]) -> int:
    details = {"host": config.dw_host, "port": config.dw_port, "dbname": config.dw_name,
               "user": config.bi_user, "password": config.bi_password,
               "ssl": False, "tunnel-enabled": False}
    existing = next((d for d in client.get("/api/database")["data"] if d["name"] == DATABASE_NAME), None)
    if existing:
        client.put(f"/api/database/{existing['id']}", json={"name": DATABASE_NAME, "details": details})
        database_id = existing["id"]
        log(f"database {DATABASE_NAME!r} (id {database_id}): connection updated")
    else:
        database_id = client.post("/api/database", json={
            "name": DATABASE_NAME, "engine": "postgres", "details": details,
            "is_full_sync": True, "auto_run_queries": True})["id"]
        log(f"database {DATABASE_NAME!r} (id {database_id}): registered as {config.bi_user}")
    client.post(f"/api/database/{database_id}/sync_schema")
    return database_id


def ensure_collection(client, name: str, log: Callable[[str], None]) -> int:
    existing = next((c for c in client.get("/api/collection")
                     if c["name"] == name and not c.get("archived") and not c.get("personal_owner_id")), None)
    if existing:
        return existing["id"]
    collection_id = client.post("/api/collection", json={"name": name, "description": "Dashboard del caso marketplace"})["id"]
    log(f"collection {name!r} (id {collection_id}): created")
    return collection_id


def template_tags(card: dict, parameters: dict) -> dict:
    return {
        variable: {
            "id": str(uuid.uuid5(TAG_NAMESPACE, f"{card['key']}:{variable}")),
            "name": variable,
            "display-name": parameters[variable]["name"],
            "type": "text",
            "required": False,
        }
        for variable in card["variables"]
    }


def card_payload(card: dict, database_id: int, collection_id: int, parameters: dict) -> dict:
    return {
        "name": card["name"],
        "description": card["description"],
        "collection_id": collection_id,
        "display": card["display"],
        "dataset_query": {"type": "native", "database": database_id,
                          "native": {"query": card["sql"], "template-tags": template_tags(card, parameters)}},
        "visualization_settings": card["visualization_settings"],
    }


def upsert_cards(client, defs: definitions.Definitions, database_id: int, collection_id: int,
                 log: Callable[[str], None]) -> dict[str, int]:
    parameters = {p["id"]: p for p in defs.dashboard["parameters"]}
    existing = {c["name"]: c["id"] for c in client.get("/api/card") if c.get("collection_id") == collection_id}
    ids = {}
    for key, card in defs.cards.items():
        payload = card_payload(card, database_id, collection_id, parameters)
        if card["name"] in existing:
            ids[key] = existing[card["name"]]
            client.put(f"/api/card/{ids[key]}", json=payload)
        else:
            ids[key] = client.post("/api/card", json=payload)["id"]
            log(f"card {card['name']!r} (id {ids[key]}): created")
    log(f"cards: {len(ids)} in place")
    return ids


def parameter_payload(parameter: dict, defs: definitions.Definitions, card_ids: dict[str, int]) -> dict:
    source = defs.cards[parameter["values_from"]]
    return {
        "id": parameter["id"], "name": parameter["name"], "slug": parameter["id"],
        "type": parameter["type"], "sectionId": "string",
        "values_query_type": "list", "values_source_type": "card",
        "values_source_config": {"card_id": card_ids[parameter["values_from"]],
                                 "value_field": ["field", source["value_column"], {"base-type": "type/Text"}]},
    }


def _text_dashcard(item: dict, dashcard_id: int) -> dict:
    return {
        "id": dashcard_id, "card_id": None, "row": item["row"], "col": item["col"],
        "size_x": item["size_x"], "size_y": item["size_y"], "parameter_mappings": [], "series": [],
        "visualization_settings": {
            "virtual_card": {"name": None, "display": "text", "visualization_settings": {},
                             "dataset_query": {}, "archived": False},
            "text": item["text"],
        },
    }


def dashcards_payload(defs: definitions.Definitions, card_ids: dict[str, int], current: list[dict]) -> list[dict]:
    """The full dashcard list, reusing the ids of the dashcards already on the dashboard
    (a card by card id, a text box by its text) so a re-run does not replace them."""
    by_card = {dc["card_id"]: dc["id"] for dc in current if dc.get("card_id")}
    by_text = {(dc.get("visualization_settings") or {}).get("text"): dc["id"] for dc in current if not dc.get("card_id")}
    fresh = iter(range(-1, -1000, -1))
    result = []
    for item in defs.dashboard["layout"]:
        if item["type"] == "text":
            result.append(_text_dashcard(item, by_text.get(item["text"], next(fresh))))
            continue
        card = defs.cards[item["card"]]
        card_id = card_ids[item["card"]]
        result.append({
            "id": by_card.get(card_id, next(fresh)), "card_id": card_id,
            "row": item["row"], "col": item["col"], "size_x": item["size_x"], "size_y": item["size_y"],
            "series": [], "visualization_settings": item.get("visualization_settings", {}),
            "parameter_mappings": [
                {"parameter_id": variable, "card_id": card_id, "target": ["variable", ["template-tag", variable]]}
                for variable in card["variables"]
            ],
        })
    return result


def upsert_dashboard(client, defs: definitions.Definitions, collection_id: int, card_ids: dict[str, int],
                     log: Callable[[str], None]) -> tuple[int, int]:
    dashboard = defs.dashboard
    existing = next((d for d in client.get("/api/dashboard")
                     if d["name"] == dashboard["name"] and d.get("collection_id") == collection_id
                     and not d.get("archived")), None)
    if existing:
        dashboard_id = existing["id"]
    else:
        dashboard_id = client.post("/api/dashboard", json={
            "name": dashboard["name"], "description": dashboard["description"], "collection_id": collection_id})["id"]
        log(f"dashboard {dashboard['name']!r} (id {dashboard_id}): created")
    current = client.get(f"/api/dashboard/{dashboard_id}").get("dashcards", [])
    dashcards = dashcards_payload(defs, card_ids, current)
    client.put(f"/api/dashboard/{dashboard_id}", json={
        "name": dashboard["name"], "description": dashboard["description"], "collection_id": collection_id,
        "parameters": [parameter_payload(p, defs, card_ids) for p in dashboard["parameters"]],
        "dashcards": dashcards,
    })
    log(f"dashboard (id {dashboard_id}): {len(dashcards)} dashcards, {len(dashboard['parameters'])} filters")
    return dashboard_id, len(dashcards)


def run(client, config: Config, defs: definitions.Definitions, log: Callable[[str], None] = print) -> dict:
    ensure_session(client, config, log)
    database_id = ensure_database(client, config, log)
    collection_id = ensure_collection(client, defs.dashboard["collection"], log)
    card_ids = upsert_cards(client, defs, database_id, collection_id, log)
    dashboard_id, dashcards = upsert_dashboard(client, defs, collection_id, card_ids, log)
    return {"database_id": database_id, "collection_id": collection_id, "cards": card_ids,
            "dashboard_id": dashboard_id, "dashcards": dashcards}


def main() -> int:
    config = Config.from_env(os.environ)
    client = MetabaseClient(config.url)
    print(f"waiting for Metabase at {config.url}", flush=True)
    client.wait_until_healthy(timeout=float(os.environ.get("MB_WAIT_SECONDS", "600")))
    try:
        summary = run(client, config, definitions.load(), log=lambda message: print(message, flush=True))
    except MetabaseError as error:
        print(f"provisioning failed: {error}", file=sys.stderr)
        return 1
    print(f"dashboard ready: {config.url}/dashboard/{summary['dashboard_id']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
