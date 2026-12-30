"""Zero-dependency HTTP server for SWYNEX Task 03: Integrate Recruiter Dashboard.

Endpoints:
  GET    /health
  GET    /api/summary
  GET    /api/tab-counts
  GET    /api/applications[?status=&role=&reviewer_role=&needs_recruiter=true&q=&sort=]
  POST   /api/applications[?strict_iso=true]
  GET    /api/applications/{id}
  PATCH  /api/applications/{id}/status
  POST   /api/applications/{id}/status
  GET    /api/applications/{id}/history
  GET    /api/applications/{id}/notes
  POST   /api/applications/{id}/notes      (recruiter only -> 403 for viewer, 400 empty note)
  GET    /  -> Recruiter Dashboard UI (web/index.html)
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .db import DEFAULT_CSV_PATH, DEFAULT_DB_PATH, PROJECT_ROOT, SORT_COLUMNS, DashboardDB
from .validation import (
    VALID_APPLICATION_ROLES,
    VALID_REVIEWER_ROLES,
    VALID_STATUSES,
    evaluate_status_change,
)

APP_DETAIL_RE = re.compile(r"^/api/applications/([^/]+)$")
APP_STATUS_RE = re.compile(r"^/api/applications/([^/]+)/status$")
APP_HISTORY_RE = re.compile(r"^/api/applications/([^/]+)/history$")
APP_NOTES_RE = re.compile(r"^/api/applications/([^/]+)/notes$")

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
}


class DashboardHandler(BaseHTTPRequestHandler):
    db: DashboardDB
    project_root: Path = PROJECT_ROOT

    def log_message(self, fmt: str, *args: Any) -> None:  # pragma: no cover
        print(f"{self.address_string()} - {fmt % args}", flush=True)

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self._send_json(404, {"error": "Not found", "code": "NOT_FOUND"})
            return
        body = path.read_bytes()
        ctype = MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> tuple[bool, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return False, "Invalid Content-Length header"
        if length <= 0:
            return False, "Empty request body; expected JSON object"
        try:
            return True, json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return False, f"Invalid JSON payload: {exc}"

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path
        qs = parse_qs(parsed.query)

        if route in ("/", "/index.html"):
            self._send_file(self.project_root / "web" / "index.html")
            return

        if route == "/health":
            tabs = self.db.get_tab_counts()
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "swynex-recruiter-dashboard",
                    "dataset_label": "synthetic-practice-dataset",
                    "total_records": tabs["all"],
                },
            )
            return

        if route == "/api/tab-counts":
            self._send_json(200, self.db.get_tab_counts())
            return

        if route == "/api/summary":
            self._send_json(200, self.db.get_summary())
            return

        if route == "/api/applications":
            status = (qs.get("status", [None])[0] or "").strip().lower() or None
            role = (qs.get("role", [None])[0] or "").strip().lower() or None
            reviewer_role = (qs.get("reviewer_role", [None])[0] or "").strip().lower() or None
            needs_recruiter = (qs.get("needs_recruiter", ["false"])[0] or "").strip().lower() in ("1", "true", "yes")
            q = (qs.get("q", [None])[0] or "").strip() or None
            sort = (qs.get("sort", ["id_asc"])[0] or "id_asc").strip().lower()

            if status and status not in VALID_STATUSES:
                self._send_json(400, {"error": f"Invalid status filter {status!r}", "code": "INVALID_FILTER"})
                return
            if role and role not in VALID_APPLICATION_ROLES:
                self._send_json(400, {"error": f"Invalid role filter {role!r}", "code": "INVALID_FILTER"})
                return
            if reviewer_role and reviewer_role not in VALID_REVIEWER_ROLES:
                self._send_json(400, {"error": f"Invalid reviewer_role filter {reviewer_role!r}", "code": "INVALID_FILTER"})
                return
            if sort not in SORT_COLUMNS:
                self._send_json(400, {"error": f"Invalid sort {sort!r}", "code": "INVALID_SORT", "allowed": sorted(SORT_COLUMNS)})
                return

            records, total = self.db.list_applications(
                status=status,
                role=role,
                reviewer_role=reviewer_role,
                needs_recruiter=needs_recruiter,
                q=q,
                sort=sort,
            )
            self._send_json(
                200,
                {
                    "dataset_label": "synthetic-practice-dataset",
                    "total": total,
                    "count": len(records),
                    "tab_counts": self.db.get_tab_counts(),
                    "filters": {
                        "status": status,
                        "role": role,
                        "reviewer_role": reviewer_role,
                        "needs_recruiter": needs_recruiter,
                        "q": q,
                        "sort": sort,
                    },
                    "records": records,
                },
            )
            return

        m_notes = APP_NOTES_RE.match(route)
        if m_notes:
            app_id = unquote(m_notes.group(1))
            if not self.db.get_application(app_id):
                self._send_json(404, {"error": f"Application {app_id!r} not found", "code": "NOT_FOUND"})
                return
            self._send_json(200, {"application_id": app_id, "notes": self.db.get_notes(app_id)})
            return

        m_hist = APP_HISTORY_RE.match(route)
        if m_hist:
            app_id = unquote(m_hist.group(1))
            if not self.db.get_application(app_id):
                self._send_json(404, {"error": f"Application {app_id!r} not found", "code": "NOT_FOUND"})
                return
            self._send_json(200, {"application_id": app_id, "history": self.db.get_history(app_id)})
            return

        m_detail = APP_DETAIL_RE.match(route)
        if m_detail:
            app_id = unquote(m_detail.group(1))
            rec = self.db.get_application(app_id)
            if not rec:
                self._send_json(404, {"error": f"Application {app_id!r} not found", "code": "NOT_FOUND"})
                return
            self._send_json(
                200,
                {
                    "record": rec,
                    "history": self.db.get_history(app_id),
                    "notes": self.db.get_notes(app_id),
                },
            )
            return

        rel = route.lstrip("/")
        if rel in ("README.md", "data/synthetic-examples.json") or rel.startswith(("input/", "work/", "validation/", "output/")):
            candidate = (self.project_root / rel).resolve()
            if str(candidate).startswith(str(self.project_root.resolve())):
                self._send_file(candidate)
                return

        self._send_json(404, {"error": "Endpoint not found", "code": "NOT_FOUND", "path": route})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path
        qs = parse_qs(parsed.query)

        if route == "/api/applications":
            ok, payload = self._read_json()
            if not ok:
                self._send_json(400, {"error": payload, "code": "INVALID_JSON"})
                return
            strict_iso = (qs.get("strict_iso", ["false"])[0] or "").lower() in ("1", "true", "yes")
            _, status_code, body = self.db.create_application(payload, strict_iso=strict_iso)
            self._send_json(status_code, body)
            return

        m_status = APP_STATUS_RE.match(route)
        if m_status:
            self._handle_status(unquote(m_status.group(1)))
            return

        m_notes = APP_NOTES_RE.match(route)
        if m_notes:
            self._handle_add_note(unquote(m_notes.group(1)))
            return

        self._send_json(404, {"error": "Endpoint not found", "code": "NOT_FOUND", "path": route})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        m_status = APP_STATUS_RE.match(parsed.path)
        if m_status:
            self._handle_status(unquote(m_status.group(1)))
            return
        self._send_json(404, {"error": "Endpoint not found", "code": "NOT_FOUND", "path": parsed.path})

    def _handle_status(self, app_id: str) -> None:
        ok, payload = self._read_json()
        if not ok or not isinstance(payload, dict):
            self._send_json(400, {"error": payload if not ok else "JSON object expected", "code": "INVALID_JSON"})
            return
        record = self.db.get_application(app_id)
        if not record:
            self._send_json(404, {"error": f"Application {app_id!r} not found", "code": "NOT_FOUND"})
            return

        target_status = payload.get("status", payload.get("target_status", ""))
        acting_role = payload.get("acting_reviewer_role", "")
        allowed, http_code, code, reason = evaluate_status_change(
            application_id=app_id,
            current_status=record["status"],
            target_status=target_status,
            acting_reviewer_role=acting_role,
        )
        if not allowed:
            self._send_json(
                http_code,
                {
                    "allowed": False,
                    "code": code,
                    "reason": reason,
                    "application_id": app_id,
                    "from_status": record["status"],
                    "to_status": str(target_status).strip().lower(),
                    "record": record,
                },
            )
            return

        updated = self.db.update_status(
            app_id,
            from_status=record["status"],
            to_status=str(target_status).strip().lower(),
            acting_reviewer_role=str(acting_role).strip().lower(),
            code=code,
            reason=reason,
        )
        self._send_json(
            200,
            {
                "allowed": True,
                "code": code,
                "reason": reason,
                "application_id": app_id,
                "from_status": record["status"],
                "to_status": updated["status"],
                "tab_counts": self.db.get_tab_counts(),
                "record": updated,
            },
        )

    def _handle_add_note(self, app_id: str) -> None:
        ok, payload = self._read_json()
        if not ok or not isinstance(payload, dict):
            self._send_json(400, {"error": payload if not ok else "JSON object expected", "code": "INVALID_JSON"})
            return
        if not self.db.get_application(app_id):
            self._send_json(404, {"error": f"Application {app_id!r} not found", "code": "NOT_FOUND"})
            return
        actor = str(payload.get("acting_reviewer_role", "")).strip().lower()
        if actor != "recruiter":
            self._send_json(
                403,
                {
                    "error": "Only 'recruiter' can add review notes; 'viewer' is read-only.",
                    "code": "UNAUTHORIZED_VIEWER_READ_ONLY",
                },
            )
            return
        note_text = str(payload.get("note_text", "")).strip()
        if not note_text:
            self._send_json(
                400,
                {
                    "error": "Field 'note_text' cannot be empty.",
                    "code": "EMPTY_REVIEW_NOTE",
                },
            )
            return
        if len(note_text) > 500:
            self._send_json(
                400,
                {
                    "error": "Field 'note_text' exceeds 500 characters.",
                    "code": "NOTE_TOO_LONG",
                },
            )
            return
        note = self.db.add_note(app_id, actor, note_text)
        self._send_json(201, {"code": "NOTE_ADDED", "note": note})


def make_server(
    host: str = "127.0.0.1",
    port: int = 0,
    *,
    db_path: Path = DEFAULT_DB_PATH,
    seed_csv: Path = DEFAULT_CSV_PATH,
    project_root: Path = PROJECT_ROOT,
) -> ThreadingHTTPServer:
    db = DashboardDB(db_path=db_path, seed_csv=seed_csv)

    class BoundHandler(DashboardHandler):
        pass

    BoundHandler.db = db
    BoundHandler.project_root = project_root
    return ThreadingHTTPServer((host, port), BoundHandler)
