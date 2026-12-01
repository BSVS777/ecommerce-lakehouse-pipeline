"""Quality stage entry point: raw -> curated (Parquet) / rejected + quality report.

    python -m quality.run                      # every entity
    python -m quality.run --entity pedidos     # only some (repeatable)
    python -m quality.run --run-date 2026-11-30

Each entity is rebuilt from ALL its raw objects and its curated / rejected
prefixes are replaced, so running twice on the same raw gives the same result
(docs/decisions.md D-15). Airflow calls `run()` directly.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

from . import lake, pseudonym
from .engine import Context, partition_dates, process_entity
from .entities import ENTITIES
from .registry import CORRECT, FLAG, REGISTRY


def _write_curated(s3, entity: str, curated, ctx: Context) -> int:
    spec = ENTITIES[entity]
    objects = {}
    if len(curated):
        if spec.partitioned:
            dates = partition_dates(entity, curated, ctx)
            for fecha, part in curated.groupby(dates, sort=True):
                objects[lake.curated_key(entity, fecha)] = lake.to_parquet_bytes(part.reset_index(drop=True))
        else:
            objects[lake.curated_key(entity, None)] = lake.to_parquet_bytes(curated)
    lake.replace_prefix(s3, lake.curated_prefix(entity), objects)
    return len(objects)


def _write_rejected(s3, entity: str, rejected, run_date: str) -> None:
    objects = {lake.rejected_key(entity, run_date): lake.to_parquet_bytes(rejected)} if len(rejected) else {}
    lake.replace_prefix(s3, lake.rejected_prefix(entity), objects)


def build_report(run_date: str, run_timestamp: str, entity_stats: dict) -> dict:
    """Per-entity counters plus one summary line per registered rule."""
    rules = {}
    for r in sorted(REGISTRY.values(), key=lambda r: r.order):
        by_entity = {e: entity_stats[e]["rules"].get(r.id, 0) for e in r.entities if e in entity_stats}
        rules[r.id] = {
            "action": r.action,
            "description": r.description,
            "entities": list(r.entities),
            "total": sum(by_entity.values()),
            "by_entity": by_entity,
        }
    return {
        "run_date": run_date,
        "run_timestamp": run_timestamp,
        "raw_objects_read": sum(s["raw_objects"] for s in entity_stats.values()),
        "entities": entity_stats,
        "rules": rules,
    }


def run(s3=None, run_date: str | None = None, entities: list[str] | None = None) -> dict:
    """Process the requested entities (default: all) and return the quality report."""
    s3 = s3 or lake.make_client()
    now = datetime.now(timezone.utc)
    run_date = run_date or now.strftime("%Y-%m-%d")
    unknown = [e for e in (entities or []) if e not in ENTITIES]
    if unknown:
        raise ValueError(f"unknown entity {unknown}; choose from {list(ENTITIES)}")
    selected = [e for e in ENTITIES if entities is None or e in entities]  # dependency order
    key = pseudonym.get_key(os.environ)  # fail before writing anything when the key is missing

    ctx = Context(loader=lambda name: lake.read_curated(s3, name))
    stats = {}
    for entity in selected:
        spec = ENTITIES[entity]
        raw, objects = lake.read_raw(s3, spec.source, entity)
        if objects == 0:
            stats[entity] = {"status": "no_raw_data", "raw_objects": 0, "rows_read": 0, "rows_consolidated": 0,
                             "rows_accepted": 0, "rows_rejected": 0, "rows_corrected": 0, "rows_flagged": 0,
                             "rules": {}}
            continue
        result = process_entity(raw, entity, ctx)
        ctx.curated[entity] = result.curated  # original values: later rules depend on them
        # Buyer identifiers are pseudonymized only on the way out (D-32).
        files = _write_curated(s3, entity, pseudonym.apply(result.curated, entity, key), ctx)
        _write_rejected(s3, entity, pseudonym.apply(result.rejected, entity, key), run_date)
        stats[entity] = {
            "status": "ok",
            "raw_objects": objects,
            "rows_read": result.rows_read,
            "rows_consolidated": result.rows_consolidated,
            "rows_accepted": len(result.curated),
            "rows_rejected": len(result.rejected),
            "rows_corrected": result.count_by_action(entity, CORRECT),
            "rows_flagged": result.count_by_action(entity, FLAG),
            "curated_files": files,
            "rules": result.rule_counts,
        }

    report = build_report(run_date, now.strftime("%Y-%m-%dT%H:%M:%SZ"), stats)
    s3.put_object(Bucket=lake.BUCKET, Key=lake.report_key(run_date), ContentType="application/json",
                  Body=json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8"))
    return report


def format_summary(report: dict) -> str:
    """Human-readable summary printed at the end of a run (dates dd/mm/yyyy)."""
    day = datetime.strptime(report["run_date"], "%Y-%m-%d").strftime("%d/%m/%Y")
    lines = [f"Quality report {day} ({report['run_timestamp']}), raw objects read: {report['raw_objects_read']}", ""]
    header = f"{'entity':<16}{'read':>9}{'consol.':>9}{'accepted':>10}{'rejected':>10}{'corrected':>11}{'flagged':>9}"
    lines += [header, "-" * len(header)]
    for name, s in report["entities"].items():
        lines.append(f"{name:<16}{s['rows_read']:>9}{s['rows_consolidated']:>9}{s['rows_accepted']:>10}"
                     f"{s['rows_rejected']:>10}{s['rows_corrected']:>11}{s['rows_flagged']:>9}")
    lines += ["", f"{'rule':<6}{'action':<9}{'rows':>8}  description"]
    for rule_id, r in report["rules"].items():
        lines.append(f"{rule_id:<6}{r['action']:<9}{r['total']:>8}  {r['description']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Quality stage: raw -> curated / rejected + report")
    parser.add_argument("--entity", action="append", choices=list(ENTITIES), help="entity to process (repeatable)")
    parser.add_argument("--run-date", help="YYYY-MM-DD used for the rejected partition and the report (default: today, UTC)")
    args = parser.parse_args(argv)
    report = run(run_date=args.run_date, entities=args.entity)
    print(format_summary(report))
    print(f"\nReport: s3://{lake.BUCKET}/{lake.report_key(report['run_date'])}")


if __name__ == "__main__":
    main()
