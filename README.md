# SWYNEX – Recruiter Dashboard (Task 03: Integrate Recruiter Dashboard)

A zero-dependency recruiter dashboard implementing live **status filters**, a **Recruiter Review Screen** with RBAC-enforced status updates and SQLite review notes, an **Overview Dashboard**, and reproducible validation evidence.

- **Scope:** **Task 03 — Integrate Recruiter Dashboard** (SWYNEX Full Stack Development Internship, Curriculum V2).
- **Preceding Baseline:** [`work/task02-baseline.json`](work/task02-baseline.json) (Task 02 API output) and [`work/working-copy.csv`](work/working-copy.csv).
- **Stack:** Python stdlib (`http.server.ThreadingHTTPServer`, `sqlite3`, `csv`, `json`, `unittest`) + self-contained offline UI (`web/index.html`) — **zero external dependencies or CDN links**.
- **Data Notice:** Fictional synthetic practice data only (`APPLICATION-0001`–`APPLICATION-0024`); zero PII, passwords, or API keys.

---

## 1. Original-to-Output Workflow

```mermaid
flowchart LR
    A["input/practice-data.csv\n(24 rows, 5 fields — Unmodified)"] --> B["work/working-copy.csv\nwork/task02-baseline.json"]
    C["input/data-dictionary.csv\n(Field & Unit Rules)"] --> D["src/validation.py\n(Schema · RBAC · Transitions)"]
    B --> E["src/db.py\n(SQLite: applications, status_history, review_notes)"]
    D --> F["src/api_server.py\n(Filters · Tab Counts · Review Notes)"]
    E --> F
    F --> G["web/index.html\n(Overview · Status Filters · Review Screen)"]
    F --> H["output/\ndashboard-records.csv/.json\nreview-audit-summary.json\nsample-review-transcript.json"]
    F --> I["tests/test_dashboard.py\n(T01–T06 HTTP Tests)"]
    I --> J["validation/\nvalidation-results.csv\ntest-evidence.log"]
```

### Seeded Dashboard Counts (`output/review-audit-summary.json`)

| Filter Tab | Count | Rule |
|---|---|---|
| `All` | **24** | All supplied CSV records |
| `Pending` | **10** | `status = 'pending'` |
| `Open` | **9** | `status = 'open'` |
| `Closed` | **5** | `status = 'closed'` *(terminal)* |
| `Needs Recruiter` | **7** | `status != 'closed' AND reviewer_role = 'viewer'` |

---

## 2. Dashboard Features

1. **Overview Dashboard:** 3 circular progress-ring KPI cards, paired vertical bar chart (`Submitted Date 1`–`5`: Total vs. Recruiter-Actionable), Role Breakdown rows, segmented `Total Applications` card, `Recent Applications` list, right-rail queue shortcuts, and review readiness metrics.
2. **Status Filters & Recruiter Review Screen:**
   - Horizontal filter tabs (`All`, `Pending`, `Open`, `Closed`, `Needs Recruiter`) synced live with `GET /api/tab-counts`.
   - Search (`?q=`), `role` filter, `reviewer_role` filter, and sorting (`id_asc`, `id_desc`, `status`, `date_asc`, `date_desc`).
   - Master-detail **Review Screen** displaying all 5 exact fields verbatim, Candidate ↔ Recruiter state labels, `Prev` / `Next` queue buttons, RBAC-enforced status buttons (`PATCH /api/applications/{id}/status`), persistent **Recruiter Review Notes** (`POST /api/applications/{id}/notes`), and live **SQLite Audit History**.
3. **API Response Notifications:** Floating toast notifications (green `2xx`, amber `400`/`404`, red `403`/`409`) plus topbar notification bell feed.
4. **Assumptions & Supplied Inputs:** Facts vs. proposed decisions, limitations, Data Dictionary table, and baseline file list.
5. **Result & Validation:** Live `T01`–`T06` table and sample review transcript (`output/sample-review-transcript.json`).

---

## 3. REST Endpoints

| Method | Endpoint | Purpose | Codes |
|---|---|---|---|
| `GET` | `/health` | Service health & total count | `200` |
| `GET` | `/api/tab-counts` | Live filter tab counts | `200` |
| `GET` | `/api/summary` | Aggregate dashboard summary | `200` |
| `GET` | `/api/applications` | Filter (`?status=&role=&reviewer_role=&needs_recruiter=true&q=&sort=`) | `200`, `400` |
| `GET` | `/api/applications/{id}` | Record detail + history + notes | `200`, `404` |
| `PATCH` / `POST` | `/api/applications/{id}/status` | Update status (`recruiter` only; `closed` terminal) | `200`, `400`, `403`, `404`, `409` |
| `GET` / `POST` | `/api/applications/{id}/notes` | Read/add recruiter review notes (`viewer` blocked) | `200`, `201`, `400`, `403`, `404` |
| `GET` | `/api/applications/{id}/history` | SQLite status audit history | `200`, `404` |

---

## 4. Validation Evidence (`T01`–`T06` — **6 / 6 PASS**)

Raw executed output: [`validation/test-evidence.log`](validation/test-evidence.log).

| ID | Test Case | Expected Result | Observed Result | Status |
|---|---|---|---|---|
| `T01` | Normal input | Tab counts `(24,10,9,5,7)`, `pending=10`, `needs_recruiter=7`, add note `201`, transition `pending → open` `200` updates counts to `pending=9`/`open=10`. | All assertions matched; detail returned 1 note and `TRANSITION_APPLIED`. | **PASS** |
| `T02` | Missing or empty input | Blank note `400 EMPTY_REVIEW_NOTE`; >500-char note `400 NOTE_TOO_LONG`; missing `acting_reviewer_role` `400`. | All three returned exact `400` codes. | **PASS** |
| `T03` | Constraint violation | Viewer denied on status (`403`) & note (`403`); `closed → open` (`409`); `open → pending` (`409`). | All four blocked with exact codes. | **PASS** |
| `T04` | Invalid filter & sort | `?status=interview` returns `400 INVALID_FILTER`; `?sort=random` returns `400 INVALID_SORT`. | Returned `400` with expected codes. | **PASS** |
| `T05` | Search, sort & not found | `?q=APPLICATION-002&sort=id_desc` sorted descending; unknown ID returns `404`. | Sorted descending incl. `APPLICATION-0024`; `404 NOT_FOUND`. | **PASS** |
| `T06` | Persistence & CSV immutability | Note persists across DB reopen; `input/practice-data.csv` SHA-256 unchanged. | Note intact; CSV SHA-256 identical. | **PASS** |

```text
Ran 6 tests in 3.517s

OK
```

---

## 5. How to Run Locally

```powershell
# 1. Start the Recruiter Dashboard on http://127.0.0.1:8082/
py start_local.py

#    (verify all 6 startup checks and exit)
py start_local.py --check

# 2. Regenerate reproducible output/ artifacts
py src/export_outputs.py

# 3. Run automated HTTP validation tests
py -m unittest -v tests/test_dashboard.py
```

---

## 6. Assumptions & Limitations

See [`docs/assumptions-and-decisions.md`](docs/assumptions-and-decisions.md). Key points:
- Application `role` (`owner`, `agent`, `requester`) is kept strictly separate from `reviewer_role` (`recruiter`, `viewer`).
- Placeholder `submitted_date` strings (`Submitted Date 1`–`5`) are preserved verbatim without silent modification.
- `acting_reviewer_role` is simulated explicitly in the UI role switcher and JSON payloads (no real authentication exists in the supplied CSV).

---

## 7. Submission Checklist

- [x] Dashboard with status filters and recruiter review screen.
- [x] Original inputs (`input/`), working copy/baseline (`work/`), and outputs (`output/`) clearly separated.
- [x] README documents tools, steps, original-to-output workflow, assumptions, and limitations.
- [x] Six validation cases (`T01`–`T06`) include expected, observed, pass/fail, and real HTTP evidence.
- [x] Zero secrets, passwords, API keys, PII, or external CDN links.
