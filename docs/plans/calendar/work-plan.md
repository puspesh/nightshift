---
plan: calendar
version: 1
---

# Calendar: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). A coder thread may take more than one task in turn.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the calendar role, its entry record and manifest | doc | nightshift-core/docs/adapters.md; nightshift-core/schemas/adapters/calendar.schema.json; nightshift-core/schemas/records/calendar-entry.json; nightshift-core/skill/nightshift-core/templates/records/calendar-entry.md; nightshift-core/schemas/config/common.schema.json; nightshift-core/docs/formats.md; nightshift-core/tests/config/test_schemas.py; nightshift-core/tests/config/fixtures/example-calendar.yaml; nightshift-core/tests/templates/test_calendar_records.py | | acceptance check 1; template tests pass | S |
| T2 | Build the files calendar adapter and the calendar commands | build | nightshift-core/adapters/calendar/files/adapter.yaml; nightshift-core/adapters/calendar/files/adapter.py; nightshift-core/skill/nightshift-core/scripts/nslib/calendar.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/docs/cli.md; nightshift-core/tests/adapters/calendar/test_files.py; nightshift-core/tests/ns/test_calendar_cli.py | T1 | acceptance checks 2 and 3 have passing tests; suite passes | M |
| T3 | Write the CHANGELOG entry and check the whole | check | nightshift-core/skill/nightshift-core/CHANGELOG.md | T2 | acceptance check 4; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1.
- Wave 2: T2, after T1.
- Wave 3: T3, the integration step; its review covers the plan as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 1 | 3 | 2 | 8h |
