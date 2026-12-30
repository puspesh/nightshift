---
plan: daily-report
version: 1
---

# S5 Daily report and weekly review: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the daily report and weekly review records and the cli contract | doc | nightshift-core/schemas/records/daily-report.json; nightshift-core/schemas/records/weekly-review.json; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_report_records.py; nightshift-core/tests/templates/test_templates.py | | acceptance check 1 for the schemas and docs; template tests pass | S |
| T2 | Build report daily | build | nightshift-core/skill/nightshift-core/scripts/nslib/report.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/report/test_daily.py | T1 | acceptance checks 2, 3 and 4 have passing tests; suite passes | M |
| T3 | Build report weekly | build | nightshift-core/skill/nightshift-core/scripts/nslib/report.py; nightshift-core/tests/report/test_weekly.py | T2 | acceptance check 5 has passing tests; suite passes | S |
| T4 | Write the report steps into the steward, orchestrator and init text | doc | nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/docs/config.md | T2 | acceptance check 6; role tests pass | S |
| T5 | Cover a day and a week end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_report.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T3; T4 | acceptance checks 7 and 8; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1 (coder), after the other plans' tasks on cli.md and formats.md.
- Wave 2: T2 (coder), after S2 T4 (flow.json wired) and the other plans' tasks on ns.py.
- Wave 3, in parallel: T3 (coder) and T4 (coder or the lead's subagent). They touch different files.
- Wave 4: T5, the integration step; its review covers S5 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 3 | 2 | 8h |
