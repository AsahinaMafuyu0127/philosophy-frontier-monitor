"""Read-only inventory of committed reports. Never rewrite a researcher's edited copy."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .report_facts import coverage_gaps
from .state import StateStore


def audit_weekly_reports(state: StateStore, directory: Path, run_id: str | None = None) -> list:
    reports = []
    for row in state.connection.execute(
        """SELECT run_id, window_start, window_end, report_path, report_sha256, stats_json
           FROM runs WHERE run_kind = 'weekly' AND status = 'success'
           AND (? IS NULL OR run_id = ?) ORDER BY window_start""",
        (run_id, run_id),
    ):
        expected = row["report_sha256"]
        path = Path(row["report_path"]) if row["report_path"] else None
        try:
            if path is None:
                status = "missing"
            elif path.resolve().parent != directory.resolve() or path.suffix != ".md":
                status = "outside_report_directory"
            elif not path.is_file():
                status = "missing"
            elif expected is None:
                status = "no_recorded_digest"
            else:
                with path.open("rb") as handle:
                    digest = hashlib.file_digest(handle, "sha256").hexdigest()
                status = "verified" if digest == expected else "changed"
        except OSError:
            status = "unreadable"
        stats = json.loads(row["stats_json"])
        reports.append(
            {
                "run_id": row["run_id"],
                "window_start": row["window_start"],
                "window_end": row["window_end"],
                "report_status": status,
                "stats": stats,
                "journal_coverage_gaps": coverage_gaps(stats),
            }
        )
    if run_id is not None and not reports:
        raise ValueError("no successful weekly run for this run ID")
    return reports
