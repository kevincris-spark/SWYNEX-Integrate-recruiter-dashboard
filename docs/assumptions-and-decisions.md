# Assumptions, Decisions & Limitations — Task 03: Recruiter Dashboard

**Project:** SWYNEX Simulated Recruitment Portal — Integrate Recruiter Dashboard (Curriculum V2 / Task 03)  
**Preceding Baseline:** [`work/task02-baseline.json`](../work/task02-baseline.json) (exported from Task 02 Application API)  
**Working Copy:** [`work/working-copy.csv`](../work/working-copy.csv) (saved before changes)  
**Data Notice:** Fictional synthetic practice data only; zero PII, passwords, or API keys.

---

## 1. Supplied Facts vs. Proposed Decisions

| Topic | Type | Detail |
|---|---|---|
| Core record schema | **Supplied fact** | 24 records with 5 fields: `application_id`, `role`, `status`, `submitted_date`, `reviewer_role`. |
| Status values | **Supplied fact** | Strictly 3 values: `pending` (10), `open` (9), `closed` (5). No extra statuses invented. |
| Role separation | **Supplied fact** | Application `role` (`owner`, `agent`, `requester`) is strictly separate from `reviewer_role` (`recruiter`, `viewer`). |
| Placeholder dates | **Supplied fact** | `data-dictionary.csv` lists `ISO date/time`, while supplied rows hold `Submitted Date 1`–`5`. Preserved verbatim and flagged `PLACEHOLDER_SYNTHETIC`. |
| Status filter tabs | **Proposed decision** | Horizontal tabs (`All`, `Pending`, `Open`, `Closed`, `Needs Recruiter`) query SQLite live via `GET /api/applications`. |
| `Needs Recruiter` queue | **Proposed decision** | Derived filter for non-terminal records whose assigned `reviewer_role` is `viewer` (`status != 'closed' AND reviewer_role = 'viewer'`, 7 rows in baseline). |
| Recruiter review notes | **Proposed extension** | SQLite table `review_notes` stores short notes (≤ 500 chars) submitted on the review screen; `viewer` is blocked (`403`) and blank notes are rejected (`400`). |
| RBAC & transitions | **Proposed decision** | `recruiter` can apply `pending → open`, `pending → closed`, `open → closed`. `viewer` is read-only (`403`); `closed → any` and `open → pending` return `409`. |

---

## 2. Known Limitations

1. **Simulated identity:** `acting_reviewer_role` is selected via the UI lens and sent in JSON requests; no real user login exists in supplied inputs.
2. **Non-ISO placeholder dates:** Sorting on `submitted_date` is lexicographical on `Submitted Date 1`–`5` rather than real timestamps.
3. **Local sandbox only:** Runs on `127.0.0.1` using Python stdlib (`ThreadingHTTPServer` + `sqlite3`) with zero external dependencies.
4. **Original CSV untouched:** All status changes and review notes persist inside `data/applications.db`, leaving `input/practice-data.csv` unmodified.
