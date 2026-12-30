"""Generate reproducible output/ artifacts for SWYNEX Task 03 (Recruiter Dashboard)."""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.api_server import make_server  # noqa: E402


def _req(opener, url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(request, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        with err:
            return err.code, json.loads(err.read().decode("utf-8"))


def export_all() -> None:
    out_dir = PROJECT_ROOT / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    opener = build_opener(ProxyHandler({}))

    with tempfile.TemporaryDirectory() as tmp:
        server = make_server("127.0.0.1", 0, db_path=Path(tmp) / "export.db")
        base = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            _, list_res = _req(opener, f"{base}/api/applications")
            _, summary_res = _req(opener, f"{base}/api/summary")

            (out_dir / "dashboard-records.json").write_text(
                json.dumps(list_res, indent=2) + "\n", encoding="utf-8"
            )
            (out_dir / "review-audit-summary.json").write_text(
                json.dumps(summary_res, indent=2) + "\n", encoding="utf-8"
            )

            fields = [
                "application_id",
                "role",
                "status",
                "submitted_date",
                "reviewer_role",
                "source",
                "candidate_visibility_label",
                "recruiter_state_label",
                "reviewer_can_transition",
                "is_terminal",
                "allowed_next_statuses",
                "date_format_status",
                "validation_status",
            ]
            with (out_dir / "dashboard-records.csv").open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                for rec in list_res["records"]:
                    row = {k: rec.get(k, "") for k in fields}
                    row["allowed_next_statuses"] = "|".join(rec.get("allowed_next_statuses", []))
                    writer.writerow(row)

            samples = []
            for label, url in (
                ("Filter tab counts", f"{base}/api/tab-counts"),
                ("Status filter: pending", f"{base}/api/applications?status=pending"),
                ("Queue filter: needs_recruiter", f"{base}/api/applications?needs_recruiter=true"),
            ):
                st, body = _req(opener, url)
                samples.append({
                    "step": label,
                    "request": url.replace(base, ""),
                    "http_status": st,
                    "response": {"total": body.get("total"), "count": body.get("count")} if "records" in body else body,
                })

            st, body = _req(
                opener,
                f"{base}/api/applications/APPLICATION-0001/notes",
                "POST",
                {"acting_reviewer_role": "recruiter", "note_text": "Synthetic review note: ready for open evaluation."},
            )
            samples.append({
                "step": "Add recruiter review note",
                "request": "POST /api/applications/APPLICATION-0001/notes",
                "http_status": st,
                "response": body,
            })

            st, body = _req(
                opener,
                f"{base}/api/applications/APPLICATION-0002/status",
                "PATCH",
                {"acting_reviewer_role": "viewer", "status": "open"},
            )
            samples.append({
                "step": "Viewer status update blocked (RBAC)",
                "request": "PATCH /api/applications/APPLICATION-0002/status",
                "http_status": st,
                "response": {"allowed": body["allowed"], "code": body["code"], "reason": body["reason"]},
            })

            st, body = _req(
                opener,
                f"{base}/api/applications/APPLICATION-0001/status",
                "PATCH",
                {"acting_reviewer_role": "recruiter", "status": "open"},
            )
            samples.append({
                "step": "Recruiter status update (pending -> open)",
                "request": "PATCH /api/applications/APPLICATION-0001/status",
                "http_status": st,
                "response": {"allowed": body["allowed"], "code": body["code"], "to_status": body["to_status"]},
            })

            (out_dir / "sample-review-transcript.json").write_text(
                json.dumps({"dataset_label": "synthetic-dashboard-transcript", "samples": samples}, indent=2) + "\n",
                encoding="utf-8",
            )
        finally:
            server.shutdown()
            server.server_close()

    print("Exported output/dashboard-records.csv, dashboard-records.json, review-audit-summary.json, sample-review-transcript.json")


if __name__ == "__main__":
    export_all()
