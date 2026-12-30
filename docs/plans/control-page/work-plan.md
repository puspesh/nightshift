---
plan: control-page
version: 1
---

# S6 Control page: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define page.json and its docs | doc | nightshift-core/schemas/records/page.json; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_page_record.py; nightshift-core/tests/templates/test_templates.py | | acceptance check 1; template tests pass | S |
| T2 | Build page.json in status rebuild | build | nightshift-core/skill/nightshift-core/scripts/nslib/page.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/tests/page/** | T1 | acceptance check 2 has passing tests; suite passes | M |
| T3 | Build the page | build | nightshift-core/control-page/index.html; nightshift-core/control-page/app.js; nightshift-core/control-page/state.js; nightshift-core/control-page/style.css; nightshift-core/control-page/samples/**; nightshift-core/tests/control_page/** | T1 | acceptance checks 3 and 4 have passing tests; suite passes | L |
| T4 | Write show and publishing into the orchestrator and replies text | doc | nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/replies.md | T2 | acceptance check 5; role tests pass | S |
| T5 | Cover a day end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_page.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T3; T4 | acceptance checks 6 and 7; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1 (coder), after the other plans' tasks on cli.md and formats.md.
- Wave 2, in parallel: T2 (coder, after S2 T4 on status.py) and T3 (coder). They touch different files; T3 builds against T1's schema and sample files.
- Wave 3: T4, after the other plans' tasks on orchestrator.md and replies.md.
- Wave 4: T5, the integration step; its review covers S6 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 4 | 2 | 8h |
