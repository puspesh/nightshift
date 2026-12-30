---
plan: core-follow-ups
version: 1
---

# Core follow-ups: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Run the card plan approval gate in the generic from-plan path | build | nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/adapters/task_store/files/from_plan.py; nightshift-core/docs/cli.md; nightshift-core/tests/ns/test_from_plan_gate.py | | acceptance check 1 has passing tests; suite passes | S |
| T2 | Guard the coordinator route and skip bad thread values | build | nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/scripts/nslib/announce.py; nightshift-core/tests/ns/test_agents_route_guard.py; nightshift-core/skill/nightshift-core/actions.md; nightshift-core/docs/cli.md; nightshift-core/tests/announce/test_bad_thread.py | T1 | acceptance checks 2 and 3 have passing tests; suite passes | S |
| T3 | Describe steward report and setup step fields, and list announcement events | build | nightshift-core/schemas/records/steward-report.json; nightshift-core/skill/nightshift-core/templates/records/steward-report.md; nightshift-core/schemas/config/common.schema.json; nightshift-core/skill/nightshift-core/scripts/nslib/ledger.py; nightshift-core/tests/templates/test_follow_up_records.py; nightshift-core/tests/ns/test_ledger_list_announcements.py; nightshift-core/docs/cli.md; nightshift-core/docs/formats.md | T2 | acceptance checks 4 and 5 have passing tests; suite passes | S |
| T5 | Build plan graph | build | nightshift-core/skill/nightshift-core/scripts/nslib/plans.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/docs/cli.md; nightshift-core/tests/plans/test_plan_graph.py | T3 | acceptance check 7 has passing tests; suite passes | S |
| T4 | Note trailers on merges and the kept credit link, and write the CHANGELOG entry | check | nightshift-core/CLAUDE.md; nightshift-core/types/development/roles/coder.md; nightshift-core/docs/genericity-check.md; nightshift-core/skill/nightshift-core/CHANGELOG.md | T1; T2; T3; T5 | acceptance check 6; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

Every build task changes docs/cli.md, so they run one after another (one task per file at a time). T1 also waits for S3 T1, which is running on cli.md and formats.md.

- Wave 1: T1.
- Wave 2: T2.
- Wave 3: T3.
- Wave 4: T5.
- Wave 5: T4, the integration step.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 4 | 2 | 8h |
