"""Export of the live dashboard as one reviewable JSON file (docs/decisions.md, D-40).

    python -m metabase.export                  # writes metabase/export/dashboard-export.json
    python -m metabase.export --check          # exit 1 when the committed file differs from the live dashboard
    python -m metabase.export --output PATH    # write elsewhere

Metabase OSS has no serialization export (it is an Enterprise feature), so this reads the same
REST API the UI uses and writes a normalized document: no database ids, no timestamps, no
credentials (cards, filters and dashcards refer to each other by name and by position), which
makes the file stable between runs and meaningful in a diff. The versioned definitions in
`metabase/dashboard/` are the source the provisioning applies; this export is the proof of what
is live and the artifact to hand in.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from metabase import provision
from metabase.client import MetabaseClient

EXPORT_FILE = Path(__file__).resolve().parent / "export" / "dashboard-export.json"


def to_json(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _parameter(parameter: dict, cards_by_id: dict) -> dict:
    exported = {key: parameter[key] for key in ("id", "name", "slug", "type") if key in parameter}
    config = parameter.get("values_source_config") or {}
    if parameter.get("values_source_type") == "card":
        exported["values_source"] = {"type": "card", "card": cards_by_id[config["card_id"]]["name"],
                                     "value_field": config["value_field"]}
    return exported


def _dashcard(dashcard: dict) -> dict:
    exported = {"row": dashcard["row"], "col": dashcard["col"],
                "size_x": dashcard["size_x"], "size_y": dashcard["size_y"]}
    if dashcard.get("card_id"):
        exported["card"] = dashcard["card"]["name"]
        exported["parameter_mappings"] = [
            {"parameter_id": m["parameter_id"], "target": m["target"]}
            for m in sorted(dashcard.get("parameter_mappings", []), key=lambda m: m["parameter_id"])
        ]
    else:
        exported["text"] = (dashcard.get("visualization_settings") or {}).get("text", "")
    return exported


def _card(card: dict) -> dict:
    native = card["dataset_query"]["native"]
    return {
        "name": card["name"],
        "description": card.get("description"),
        "display": card["display"],
        "sql": native["query"],
        "template_tags": sorted(native.get("template-tags", {})),
        "visualization_settings": card.get("visualization_settings") or {},
    }


def build_export(client, dashboard_name: str) -> dict:
    """The live dashboard, its filters, its dashcards and every question of its collection."""
    summary = next(d for d in client.get("/api/dashboard") if d["name"] == dashboard_name)
    dashboard = client.get(f"/api/dashboard/{summary['id']}")
    collection = next(c for c in client.get("/api/collection") if c["id"] == dashboard["collection_id"])
    cards = [c for c in client.get("/api/card") if c.get("collection_id") == dashboard["collection_id"]]
    database = client.get(f"/api/database/{cards[0]['database_id']}")
    cards_by_id = {c["id"]: c for c in cards}
    dashcards = sorted(dashboard["dashcards"], key=lambda dc: (dc["row"], dc["col"]))
    return {
        "metabase_version": client.get("/api/session/properties")["version"]["tag"],
        "database": {"name": database["name"], "engine": database["engine"],
                     "dbname": database["details"]["dbname"], "user": database["details"]["user"]},
        "collection": collection["name"],
        "dashboard": {
            "name": dashboard["name"],
            "description": dashboard.get("description"),
            "parameters": [_parameter(p, cards_by_id) for p in dashboard["parameters"]],
            "dashcards": [_dashcard(dc) for dc in dashcards],
        },
        "cards": [_card(c) for c in sorted(cards, key=lambda c: c["name"])],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the live Metabase dashboard to JSON.")
    parser.add_argument("--output", type=Path, default=EXPORT_FILE)
    parser.add_argument("--check", action="store_true", help="compare with the committed file, write nothing")
    args = parser.parse_args(argv)

    from metabase import definitions

    config = provision.Config.from_env(os.environ)
    client = MetabaseClient(config.url)
    client.wait_until_healthy(timeout=120)
    client.session = client.post("/api/session", json={"username": config.admin_email,
                                                         "password": config.admin_password})["id"]
    text = to_json(build_export(client, definitions.load().dashboard["name"]))
    if args.check:
        same = args.output.exists() and args.output.read_text(encoding="utf-8") == text
        print("export is up to date" if same else f"{args.output} differs from the live dashboard")
        return 0 if same else 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(f"exported {len(text.splitlines())} lines to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
