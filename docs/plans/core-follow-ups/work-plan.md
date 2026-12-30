---
plan: core-follow-ups
version: 1
---

# Core follow-ups: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Run the card plan approval gate in the generic from-plan path | build | nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/adapters/task_store/files/from_plan.py; nightshift-core/tests/ns/test_from_plan_gate.py | | acceptance check 1 has passing tests; suite passes | S |
| T2 | Guard the coordinator route and skip bad thread values | build | nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/scripts/nslib/announce.py; nightshift-core/tests/ns/test_agents_route_guard.py; nightshift-core/tests/announce/test_bad_thread.py | | acceptance checks 2 and 3 have passing tests; suite passes | S |
| T3 | Describe steward report and setup step fields, and list announcement events | build | nightshift-core/schemas/records/steward-report.json; nightshift-core/skill/nightshift-core/templates/records/steward-report.md; nightshift-core/schemas/config/common.schema.json; nightshift-core/skill/nightshift-core/scripts/nslib/ledger.py; nightshift-core/tests/templates/test_follow_up_records.py; nightshift-core/tests/ns/test_ledger_list_announcements.py | | acceptance checks 4 and 5 have passing tests; suite passes | S |
| T4 | Note the kept credit link and write the CHANGELOG entry | check | nightshift-core/docs/genericity-check.md; nightshift-core/skill/nightshift-core/CHANGELOG.md | T1; T2; T3 | acceptance check 6; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1, in parallel: T1, T2 and T3 (lead's subagents or coders, as the limit allows). They touch different files; each waits for other plans' running tasks on its files.
- Wave 2: T4, the integration step.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 4 | 2 | 8h |
