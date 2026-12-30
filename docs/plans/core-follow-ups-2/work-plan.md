---
plan: core-follow-ups-2
version: 1
---

# Core follow-ups 2: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | List report schedules only after an applied change switched them on | build | nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/schemas/records/change.json; nightshift-core/skill/nightshift-core/templates/records/change.md; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/ns/test_report_schedules.py | | acceptance check 1 has passing tests; suite passes | S |
| T2 | Add the report shown command | build | nightshift-core/skill/nightshift-core/scripts/nslib/report.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/docs/cli.md; nightshift-core/tests/report/test_report_shown.py | T1 | acceptance check 2 has passing tests; suite passes | S |
| T3 | Record goal reasons and plan open times | build | nightshift-core/schemas/records/status.json; nightshift-core/skill/nightshift-core/scripts/nslib/flow.py; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/docs/formats.md; nightshift-core/tests/flow/test_plan_since.py; nightshift-core/schemas/records/run-record.json; nightshift-core/skill/nightshift-core/templates/records/run-record.md; nightshift-core/tests/templates/test_goal_reasons.py | T1 | acceptance check 3 has passing tests; suite passes | S |
| T4 | Close tasks through the store, refuse a second init, raise remove to-dos once | build | nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/adapters/task_store/files/adapter.py; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/docs/cli.md; nightshift-core/docs/formats.md; nightshift-core/tests/apply/test_end_fixes.py | T1; T2; T3 | acceptance check 4 has passing tests; suite passes | S |
| T5 | Write the CHANGELOG entry and check the whole | check | nightshift-core/skill/nightshift-core/CHANGELOG.md | T1; T2; T3; T4 | acceptance check 5; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

One task per file at a time: T1 shares docs/cli.md and docs/formats.md with T2, T3 and T4, so it goes first.

- Wave 1: T1 (the must-fix).
- Wave 2, in parallel: T2 (cli.md, orchestrator.md) and T3 (formats.md, schemas, lead.md); no shared file.
- Wave 3: T4 (after T1 on apply.py, T2 on cli.md, T3 on formats.md).
- Wave 4: T5, the integration step.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 8h |
