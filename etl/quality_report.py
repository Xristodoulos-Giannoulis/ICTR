#!/usr/bin/env python3
"""Run etl/quality_checks.sql and write the data-quality report.

Outputs (committed):
    reports/data_quality.md
    reports/data_quality.json

Exit code 1 if any hard check fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

COLUMNS = [
    "category",
    "check_name",
    "severity",
    "status",
    "metric_value",
    "unit",
    "details",
]


def format_value(row: dict) -> str:
    value = row.get("metric_value")
    if value is None:
        return ""
    unit = row.get("unit") or ""
    text = f"{value:g}" if isinstance(value, float) else str(value)
    return f"{text} {unit}".strip()


def write_markdown(rows: list[dict], db_path: str, generated: str) -> str:
    counts = {"PASS": 0, "FAIL": 0, "INFO": 0}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    lines = [
        "# Data quality report",
        "",
        f"- Generated: {generated}",
        f"- Database: `{db_path}`",
        f"- Checks: {len(rows)} "
        f"(PASS {counts['PASS']}, FAIL {counts['FAIL']}, INFO {counts['INFO']})",
        "",
    ]

    failures = [row for row in rows if row["status"] == "FAIL"]
    if failures:
        lines += ["## Failures", ""]
        for row in failures:
            lines.append(
                f"- **{row['check_name']}** ({row['category']}): "
                f"{format_value(row)}"
            )
        lines.append("")
    else:
        lines += ["No hard check failed.", ""]

    lines += ["## All checks", ""]

    categories: dict[str, list[dict]] = {}
    for row in rows:
        categories.setdefault(row["category"], []).append(row)

    for category, items in categories.items():
        lines += [f"### {category}", "", "| Check | Status | Value | Details |",
                  "|---|---|---|---|"]
        for row in items:
            details = (row.get("details") or "").replace("|", "\\|")
            lines.append(
                f"| {row['check_name']} | {row['status']} | "
                f"{format_value(row)} | {details} |"
            )
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duckdb", default="ictr_local.duckdb")
    parser.add_argument("--checks", default="etl/quality_checks.sql")
    parser.add_argument("--out-dir", default="reports")
    args = parser.parse_args(argv)

    if not Path(args.duckdb).exists():
        print(f"Database not found: {args.duckdb}", file=sys.stderr)
        return 2

    con = duckdb.connect(args.duckdb, read_only=True)
    try:
        cursor = con.execute(Path(args.checks).read_text(encoding="utf-8"))
        rows = [dict(zip(COLUMNS, record)) for record in cursor.fetchall()]
    finally:
        con.close()

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "generated_at": generated,
        "database": str(Path(args.duckdb).resolve()),
        "checks": rows,
    }
    (out_dir / "data_quality.json").write_text(
        json.dumps(payload, indent=2, default=str), encoding="utf-8"
    )
    (out_dir / "data_quality.md").write_text(
        write_markdown(rows, args.duckdb, generated), encoding="utf-8"
    )

    failures = [row for row in rows if row["status"] == "FAIL"]
    print(f"checks: {len(rows)}, failures: {len(failures)}")
    print(f"wrote {out_dir / 'data_quality.md'} and data_quality.json")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
