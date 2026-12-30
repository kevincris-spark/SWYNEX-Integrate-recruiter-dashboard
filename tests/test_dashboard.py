"""Automated HTTP validation suite for SWYNEX Task 03: Integrate Recruiter Dashboard."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.api_server import make_server  # noqa: E402
from src.db import DashboardDB  # noqa: E402

INPUT_CSV = PROJECT_ROOT / "input" / "practice-data.csv"


def _http(opener, url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        with err:
            return err.code, json.loads(err.read().decode("utf-8"))


class TestTask03RecruiterDashboard(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "dash.db"
        self.csv_hash_before = hashlib.sha256(INPUT_CSV.read_bytes()).hexdigest()
        self.server = make_server("127.0.0.1", 0, db_path=self.db_path, seed_csv=INPUT_CSV)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.opener = build_opener(ProxyHandler({}))

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self._tmp.cleanup()

    def test_t01_normal_filters_tabs_and_review_screen(self) -> None:
        """T01: Normal input -- tab counts, status filters, needs_recruiter queue, recruiter note & review status update."""
        st, tabs = _http(self.opener, f"{self.base}/api/tab-counts")
        self.assertEqual(st, 200)
        self.assertEqual((tabs["all"], tabs["pending"], tabs["open"], tabs["closed"], tabs["needs_recruiter"]), (24, 10, 9, 5, 7))

        st, pend = _http(self.opener, f"{self.base}/api/applications?status=pending")
        self.assertEqual(st, 200)
        self.assertEqual(pend["count"], 10)
        self.assertTrue(all(r["status"] == "pending" for r in pend["records"]))

        st, needs = _http(self.opener, f"{self.base}/api/applications?needs_recruiter=true")
        self.assertEqual(st, 200)
        self.assertEqual(needs["count"], 7)
        self.assertTrue(all(r["status"] != "closed" and r["reviewer_role"] == "viewer" for r in needs["records"]))

        st, note_res = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0001/notes",
            "POST",
            {"acting_reviewer_role": "recruiter", "note_text": "Ready for active screening."},
        )
        self.assertEqual(st, 201)
        self.assertEqual(note_res["code"], "NOTE_ADDED")

        st, upd = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0001/status",
            "PATCH",
            {"acting_reviewer_role": "recruiter", "status": "open"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(upd["to_status"], "open")
        self.assertEqual(upd["tab_counts"]["pending"], 9)
        self.assertEqual(upd["tab_counts"]["open"], 10)

        st, detail = _http(self.opener, f"{self.base}/api/applications/APPLICATION-0001")
        self.assertEqual(st, 200)
        self.assertEqual(len(detail["notes"]), 1)
        self.assertEqual(detail["history"][0]["code"], "TRANSITION_APPLIED")

    def test_t02_missing_or_empty_input(self) -> None:
        """T02: Missing/empty input -- blank note returns 400 EMPTY_REVIEW_NOTE; missing acting_reviewer_role rejected."""
        st, empty_note = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0001/notes",
            "POST",
            {"acting_reviewer_role": "recruiter", "note_text": "   "},
        )
        self.assertEqual(st, 400)
        self.assertEqual(empty_note["code"], "EMPTY_REVIEW_NOTE")

        st, long_note = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0001/notes",
            "POST",
            {"acting_reviewer_role": "recruiter", "note_text": "x" * 505},
        )
        self.assertEqual(st, 400)
        self.assertEqual(long_note["code"], "NOTE_TOO_LONG")

        st, missing_actor = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0001/status",
            "PATCH",
            {"status": "open"},
        )
        self.assertEqual(st, 400)
        self.assertEqual(missing_actor["code"], "MISSING_ACTING_REVIEWER_ROLE")

    def test_t03_constraint_violations_rbac_and_terminal_state(self) -> None:
        """T03: Constraint violation -- viewer denied on status (403) and note (403); closed->open (409); open->pending (409)."""
        st, v_status = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0002/status",
            "PATCH",
            {"acting_reviewer_role": "viewer", "status": "open"},
        )
        self.assertEqual(st, 403)
        self.assertEqual(v_status["code"], "UNAUTHORIZED_VIEWER_READ_ONLY")

        st, v_note = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0002/notes",
            "POST",
            {"acting_reviewer_role": "viewer", "note_text": "Unauthorized note attempt."},
        )
        self.assertEqual(st, 403)
        self.assertEqual(v_note["code"], "UNAUTHORIZED_VIEWER_READ_ONLY")

        st, c_res = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0004/status",
            "PATCH",
            {"acting_reviewer_role": "recruiter", "status": "open"},
        )
        self.assertEqual(st, 409)
        self.assertEqual(c_res["code"], "TERMINAL_STATE_CLOSED")

        st, b_res = _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0011/status",
            "PATCH",
            {"acting_reviewer_role": "recruiter", "status": "pending"},
        )
        self.assertEqual(st, 409)
        self.assertEqual(b_res["code"], "PROHIBITED_TRANSITION")

    def test_t04_invalid_filters_and_sort(self) -> None:
        """T04: Invalid status filter and invalid sort parameter return 400."""
        st, bad_st = _http(self.opener, f"{self.base}/api/applications?status=interview")
        self.assertEqual(st, 400)
        self.assertEqual(bad_st["code"], "INVALID_FILTER")

        st, bad_sort = _http(self.opener, f"{self.base}/api/applications?sort=random")
        self.assertEqual(st, 400)
        self.assertEqual(bad_sort["code"], "INVALID_SORT")

    def test_t05_search_sort_and_not_found(self) -> None:
        """T05: Search by ID and desc sort work; unknown ID returns 404."""
        st, found = _http(self.opener, f"{self.base}/api/applications?q=APPLICATION-002&sort=id_desc")
        self.assertEqual(st, 200)
        ids = [r["application_id"] for r in found["records"]]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertIn("APPLICATION-0024", ids)

        st, nf = _http(self.opener, f"{self.base}/api/applications/APPLICATION-9999/notes")
        self.assertEqual(st, 404)
        self.assertEqual(nf["code"], "NOT_FOUND")

    def test_t06_persistence_and_csv_immutability(self) -> None:
        """T06: Review note persists across DB reopen while input/practice-data.csv stays unmodified."""
        _http(
            self.opener,
            f"{self.base}/api/applications/APPLICATION-0006/notes",
            "POST",
            {"acting_reviewer_role": "recruiter", "note_text": "Persistence check note."},
        )
        reopened = DashboardDB(db_path=self.db_path, seed_csv=INPUT_CSV)
        notes = reopened.get_notes("APPLICATION-0006")
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["note_text"], "Persistence check note.")
        self.assertEqual(self.csv_hash_before, hashlib.sha256(INPUT_CSV.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
