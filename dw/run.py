"""Warehouse entry point: curated -> PostgreSQL star schema.

    python -m dw.run ddl        # create schema, tables, indexes, unknown members
    python -m dw.run dims       # upsert the dimensions from curated
    python -m dw.run facts      # rebuild the fact tables from curated (one transaction)
    python -m dw.run validate   # compare the warehouse with curated; exit status 1 on mismatch
    python -m dw.run cube       # create / refresh the OLAP cube objects (ROLLUP, CUBE, materialized view)
    python -m dw.run all        # ddl + dims + facts + validate (the default; the cube is separate)

Rerunning any command gives the same rows (docs/decisions.md D-23). Airflow calls
`load_dimensions`, `load_facts`, `validate` and `refresh_cube` directly.
"""
from __future__ import annotations

import argparse
import sys

from . import db, source
from .cube import refresh_cube
from .load import load_dimensions, load_facts
from .validate import format_report, validate

__all__ = ["load_dimensions", "load_facts", "validate", "refresh_cube", "run_all", "main"]


def run_all(conn=None, s3=None, write_report: bool = True) -> dict:
    """DDL, dimensions, facts and validation, reading curated once. Returns the validation result."""
    frames = source.read_curated_frames(s3)
    print_summary("dimensiones", load_dimensions(conn=conn, s3=s3, frames=frames))
    print_summary("hechos", load_facts(conn=conn, s3=s3, frames=frames))
    return validate(conn=conn, s3=s3, frames=frames, write_report=write_report)


def print_summary(title: str, result: dict) -> None:
    print(f"Carga de {title}:")
    for table, counts in result.items():
        detail = counts if isinstance(counts, int) else ", ".join(f"{k}={v}" for k, v in counts.items())
        print(f"  {table:<26} {detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dw.run", description="Curated zone -> star schema in PostgreSQL.")
    parser.add_argument("command", nargs="?", default="all", choices=["ddl", "dims", "facts", "validate", "cube", "all"])
    parser.add_argument("--no-report", action="store_true", help="do not write the validation report to MinIO")
    args = parser.parse_args(argv)
    try:
        if args.command == "ddl":
            connection = db.connect()
            try:
                db.run_ddl(connection)
            finally:
                connection.close()
            print("Esquema dw creado o ya existente.")
            return 0
        if args.command == "dims":
            print_summary("dimensiones", load_dimensions())
            return 0
        if args.command == "facts":
            print_summary("hechos", load_facts())
            return 0
        if args.command == "cube":
            print_summary("cubo OLAP (filas por objeto)", refresh_cube())
            return 0
        result = validate(write_report=not args.no_report) if args.command == "validate" \
            else run_all(write_report=not args.no_report)
    except LookupError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print()
    print(format_report(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
