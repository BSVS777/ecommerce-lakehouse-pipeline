"""Retention policy enforcement (docs/security.md, decision D-34).

    python -m security.retention                      # dry run: list what would be deleted
    python -m security.retention --apply              # delete it
    python -m security.retention --days raw=30        # try another period for one zone
    python -m security.retention --today 2027-06-01   # evaluate the policy as of another date

An object is expired when its `fecha=YYYY-MM-DD` partition is more than N days before
today. Objects without a date partition (the reference tables of curated) and the whole
curated zone (derived data, rebuilt from raw) are never touched. The latest complete
backup (the one with a manifest) is always kept, even when it is older than its period,
so the lake never ends up with no restorable copy.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime, timezone

from . import storage

# zone prefix -> days to keep (see the table in docs/security.md)
POLICY = {
    "raw/": 365,       # source copies; the quality stage rebuilds curated from ALL raw (D-15)
    "rejected/": 90,   # rejected rows with their reason, for data-quality follow-up
    "reports/": 180,   # quality and warehouse validation reports (audit trail)
    "backups/": 30,    # dumps and manifests: a monthly window, always at least the latest
}

_FECHA = re.compile(r"/fecha=(\d{4}-\d{2}-\d{2})(?:/|$)")
_ZONE_NAMES = {zone.rstrip("/"): zone for zone in POLICY}


def partition_date(key: str) -> date | None:
    match = _FECHA.search(key)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_overrides(items: list[str]) -> dict[str, int]:
    """`["raw=30", "backups=7"]` -> `{"raw/": 30, "backups/": 7}`."""
    overrides = {}
    for item in items:
        name, _, value = item.partition("=")
        if name not in _ZONE_NAMES:
            raise ValueError(f"unknown zone '{name}'; choose from {sorted(_ZONE_NAMES)}")
        days = int(value)
        if days < 1:
            raise ValueError(f"days for '{name}' must be at least 1")
        overrides[_ZONE_NAMES[name]] = days
    return overrides


def latest_backup_dir(keys: list[str]) -> str | None:
    """`backups/fecha=<date>/<id>/` of the newest complete backup (the one with a manifest)."""
    manifests = sorted(k for k in keys if k.startswith("backups/") and k.endswith("/manifest.json"))
    return manifests[-1].removesuffix("manifest.json") if manifests else None


def run(s3, today: date, apply: bool = False, policy: dict[str, int] | None = None) -> dict:
    policy = policy or POLICY
    zones = {}
    total_deleted = 0
    for zone, days in policy.items():
        keys = storage.list_keys(s3, zone)
        keep_dir = latest_backup_dir(keys) if zone == "backups/" else None
        expired, protected, undated = [], 0, 0
        for key in keys:
            fecha = partition_date(key)
            if fecha is None:
                undated += 1
            elif (today - fecha).days > days:
                if keep_dir and key.startswith(keep_dir):
                    protected += 1
                else:
                    expired.append(key)
        deleted = 0
        if apply:
            for start in range(0, len(expired), 1000):
                batch = [{"Key": k} for k in expired[start:start + 1000]]
                s3.delete_objects(Bucket=storage.BUCKET, Delete={"Objects": batch})
            deleted = len(expired)
        total_deleted += deleted
        zones[zone] = {"days": days, "scanned": len(keys), "undated": undated, "expired": len(expired),
                       "protected": protected, "deleted": deleted}
    return {"today": today.isoformat(), "applied": apply, "zones": zones, "total_deleted": total_deleted}


def format_report(report: dict) -> str:
    day = datetime.strptime(report["today"], "%Y-%m-%d").strftime("%d/%m/%Y")
    mode = "APPLY" if report["applied"] else "DRY RUN (nothing is deleted; add --apply)"
    lines = [f"Retention as of {day}: {mode}", ""]
    header = f"{'zone':<12}{'days':>6}{'objects':>9}{'undated':>9}{'expired':>9}{'kept (latest backup)':>22}{'deleted':>9}"
    lines += [header, "-" * len(header)]
    for zone, z in report["zones"].items():
        lines.append(f"{zone:<12}{z['days']:>6}{z['scanned']:>9}{z['undated']:>9}{z['expired']:>9}"
                     f"{z['protected']:>22}{z['deleted']:>9}")
    lines += ["", "curated/ is derived data (rebuilt from raw) and has no age limit."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Delete lake objects older than their retention period")
    parser.add_argument("--apply", action="store_true", help="delete (default: dry run)")
    parser.add_argument("--today", help="YYYY-MM-DD reference date (default: today, UTC)")
    parser.add_argument("--days", action="append", default=[], metavar="ZONE=N",
                        help="override a period, e.g. raw=30 (zones: raw, rejected, reports, backups)")
    args = parser.parse_args(argv)
    try:
        overrides = parse_overrides(args.days)
    except ValueError as error:
        parser.error(str(error))
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else datetime.now(timezone.utc).date()
    report = run(storage.make_client(), today, apply=args.apply, policy={**POLICY, **overrides})
    print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
