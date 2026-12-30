"""SQLite storage layer for SWYNEX Task 03: Integrate Recruiter Dashboard.

Extends the Task 02 schema with a `review_notes` table (proposed extension for the
recruiter review screen), live tab counts, and `needs_recruiter` / sort filtering.
Original `input/practice-data.csv` is never modified.
"""

from __future__ import annotations

import csv
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .validation import REQUIRED_FIELDS, enrich_row, validate_application_payload

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV_PATH = PROJECT_ROOT / "input" / "practice-data.csv"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "applications.db"

SORT_COLUMNS = {
    "id_asc": "application_id ASC",
    "id_desc": "application_id DESC",
    "status": "status ASC, application_id ASC",
    "date_asc": "submitted_date ASC, application_id ASC",
    "date_desc": "submitted_date DESC, application_id ASC",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class DashboardDB:
    """Thread-safe SQLite wrapper using short-lived closed connections."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH, seed_csv: Path = DEFAULT_CSV_PATH) -> None:
        self.db_path = Path(db_path)
        self.seed_csv = Path(seed_csv)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        if self.seed_csv.exists():
            self.seed_from_csv(self.seed_csv)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS applications (
                    application_id TEXT PRIMARY KEY,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'agent', 'requester')),
                    status TEXT NOT NULL CHECK (status IN ('pending', 'open', 'closed')),
                    submitted_date TEXT NOT NULL,
                    reviewer_role TEXT NOT NULL CHECK (reviewer_role IN ('recruiter', 'viewer')),
                    source TEXT NOT NULL DEFAULT 'supplied_csv',
                    date_format_status TEXT NOT NULL,
                    validation_status TEXT NOT NULL,
                    validation_notes TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS status_history (
                    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id TEXT NOT NULL,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    acting_reviewer_role TEXT NOT NULL,
                    code TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    changed_at TEXT NOT NULL,
                    FOREIGN KEY (application_id) REFERENCES applications(application_id)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS review_notes (
                    note_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id TEXT NOT NULL,
                    acting_reviewer_role TEXT NOT NULL CHECK (acting_reviewer_role IN ('recruiter')),
                    note_text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (application_id) REFERENCES applications(application_id)
                        ON DELETE CASCADE
                );
                """
            )

    def seed_from_csv(self, csv_path: Path) -> int:
        inserted = 0
        now = utc_now_iso()
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                raise ValueError(f"Missing CSV header in {csv_path}")
            missing = [col for col in REQUIRED_FIELDS if col not in reader.fieldnames]
            if missing:
                raise ValueError(f"Missing required columns in {csv_path}: {missing}")
            rows = list(reader)

        with self._connect() as conn:
            for row in rows:
                app_id = str(row["application_id"])
                if conn.execute(
                    "SELECT 1 FROM applications WHERE application_id = ?", (app_id,)
                ).fetchone():
                    continue
                val = validate_application_payload(row, strict_iso=False)
                notes = list(val.errors) + list(val.warnings)
                conn.execute(
                    """
                    INSERT INTO applications (
                        application_id, role, status, submitted_date, reviewer_role,
                        source, date_format_status, validation_status, validation_notes,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'supplied_csv', ?, ?, ?, ?, ?)
                    """,
                    (
                        app_id,
                        row["role"],
                        row["status"],
                        row["submitted_date"],
                        row["reviewer_role"],
                        val.date_format_status,
                        val.validation_status,
                        "; ".join(notes) if notes else "OK",
                        now,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO status_history (
                        application_id, from_status, to_status, acting_reviewer_role,
                        code, reason, changed_at
                    ) VALUES (?, NULL, ?, 'system_seed', 'INITIAL_SEED', ?, ?)
                    """,
                    (app_id, row["status"], f"Seeded verbatim from {csv_path.name}", now),
                )
                inserted += 1
        return inserted

    def list_applications(
        self,
        *,
        status: str | None = None,
        role: str | None = None,
        reviewer_role: str | None = None,
        needs_recruiter: bool = False,
        q: str | None = None,
        sort: str = "id_asc",
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []

        if status:
            clauses.append("status = ?")
            params.append(status.strip().lower())
        if role:
            clauses.append("role = ?")
            params.append(role.strip().lower())
        if reviewer_role:
            clauses.append("reviewer_role = ?")
            params.append(reviewer_role.strip().lower())
        if needs_recruiter:
            clauses.append("status != 'closed' AND reviewer_role = 'viewer'")
        if q:
            clauses.append("LOWER(application_id) LIKE ?")
            params.append(f"%{q.strip().lower()}%")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = SORT_COLUMNS.get(sort, "application_id ASC")

        with self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS c FROM applications {where_sql}", params
            ).fetchone()["c"]
            rows = conn.execute(
                f"SELECT * FROM applications {where_sql} ORDER BY {order_sql}", params
            ).fetchall()
        return [enrich_row(dict(r)) for r in rows], int(total)

    def get_tab_counts(self) -> dict[str, int]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM applications").fetchone()["c"]
            pending = conn.execute("SELECT COUNT(*) AS c FROM applications WHERE status = 'pending'").fetchone()["c"]
            open_c = conn.execute("SELECT COUNT(*) AS c FROM applications WHERE status = 'open'").fetchone()["c"]
            closed = conn.execute("SELECT COUNT(*) AS c FROM applications WHERE status = 'closed'").fetchone()["c"]
            needs = conn.execute(
                "SELECT COUNT(*) AS c FROM applications WHERE status != 'closed' AND reviewer_role = 'viewer'"
            ).fetchone()["c"]
            notes = conn.execute("SELECT COUNT(*) AS c FROM review_notes").fetchone()["c"]
        return {
            "all": int(total),
            "pending": int(pending),
            "open": int(open_c),
            "closed": int(closed),
            "needs_recruiter": int(needs),
            "review_notes": int(notes),
        }

    def get_application(self, application_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id,),
            ).fetchone()
        return enrich_row(dict(row)) if row else None

    def get_history(self, application_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT history_id, application_id, from_status, to_status,
                       acting_reviewer_role, code, reason, changed_at
                FROM status_history
                WHERE application_id = ?
                ORDER BY history_id DESC
                """,
                (application_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_notes(self, application_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT note_id, application_id, acting_reviewer_role, note_text, created_at
                FROM review_notes
                WHERE application_id = ?
                ORDER BY note_id DESC
                """,
                (application_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_note(self, application_id: str, acting_reviewer_role: str, note_text: str) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO review_notes (application_id, acting_reviewer_role, note_text, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (application_id, acting_reviewer_role, note_text, now),
            )
            note_id = cur.lastrowid
            row = conn.execute(
                "SELECT note_id, application_id, acting_reviewer_role, note_text, created_at FROM review_notes WHERE note_id = ?",
                (note_id,),
            ).fetchone()
        return dict(row)

    def create_application(
        self,
        payload: dict[str, Any],
        *,
        strict_iso: bool = False,
    ) -> tuple[bool, int, dict[str, Any]]:
        val = validate_application_payload(payload, strict_iso=strict_iso)
        if not val.ok:
            return (
                False,
                400,
                {
                    "error": "Validation failed",
                    "code": "VALIDATION_FAILED",
                    "validation_status": val.validation_status,
                    "date_format_status": val.date_format_status,
                    "errors": list(val.errors),
                    "warnings": list(val.warnings),
                },
            )

        app_id = str(payload["application_id"]).strip()
        now = utc_now_iso()
        notes = list(val.errors) + list(val.warnings)

        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO applications (
                        application_id, role, status, submitted_date, reviewer_role,
                        source, date_format_status, validation_status, validation_notes,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'synthetic_api', ?, ?, ?, ?, ?)
                    """,
                    (
                        app_id,
                        str(payload["role"]).strip(),
                        str(payload["status"]).strip(),
                        str(payload["submitted_date"]).strip(),
                        str(payload["reviewer_role"]).strip(),
                        val.date_format_status,
                        val.validation_status,
                        "; ".join(notes) if notes else "OK",
                        now,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO status_history (
                        application_id, from_status, to_status, acting_reviewer_role,
                        code, reason, changed_at
                    ) VALUES (?, NULL, ?, 'api_create', 'CREATED', ?, ?)
                    """,
                    (app_id, str(payload["status"]).strip(), "Created via POST /api/applications", now),
                )
        except sqlite3.IntegrityError:
            return (
                False,
                409,
                {
                    "error": f"Application {app_id!r} already exists.",
                    "code": "DUPLICATE_APPLICATION_ID",
                    "application_id": app_id,
                },
            )

        return (
            True,
            201,
            {
                "dataset_label": "synthetic-api-dataset",
                "code": "CREATED",
                "record": self.get_application(app_id),
            },
        )

    def update_status(
        self,
        application_id: str,
        *,
        from_status: str,
        to_status: str,
        acting_reviewer_role: str,
        code: str,
        reason: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE applications SET status = ?, updated_at = ? WHERE application_id = ?",
                (to_status, now, application_id),
            )
            conn.execute(
                """
                INSERT INTO status_history (
                    application_id, from_status, to_status, acting_reviewer_role,
                    code, reason, changed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (application_id, from_status, to_status, acting_reviewer_role, code, reason, now),
            )
        return self.get_application(application_id) or {}

    def get_summary(self) -> dict[str, Any]:
        records, total = self.list_applications()
        tabs = self.get_tab_counts()
        return {
            "dataset_label": "synthetic-practice-dataset",
            "source_csv": "input/practice-data.csv",
            "preceding_baseline": "work/task02-baseline.json",
            "storage": "SQLite (data/applications.db)",
            "total_records": total,
            "tab_counts": tabs,
            "status_counts": dict(Counter(r["status"] for r in records)),
            "role_counts": dict(Counter(r["role"] for r in records)),
            "reviewer_role_counts": dict(Counter(r["reviewer_role"] for r in records)),
            "source_counts": dict(Counter(r["source"] for r in records)),
            "date_format_status_counts": dict(Counter(r["date_format_status"] for r in records)),
            "validation_status_counts": dict(Counter(r["validation_status"] for r in records)),
            "reviewer_can_transition_counts": dict(
                Counter(str(r["reviewer_can_transition"]) for r in records)
            ),
        }
