---
plan: learning
version: 1
---

# S10 Learning every day: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define lesson, doc edit, seen.json and the doc-edit ledger kind | doc | nightshift-core/schemas/records/lesson.json; nightshift-core/schemas/records/doc-edit.json; nightshift-core/schemas/records/seen.json; nightshift-core/schemas/records/ledger-event.json; nightshift-core/skill/nightshift-core/templates/records/lesson.md; nightshift-core/skill/nightshift-core/templates/records/doc-edit.md; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_lesson_records.py | | acceptance check 1; template tests pass | S |
| T2 | Build lesson add and L-numbers | build | nightshift-core/skill/nightshift-core/scripts/nslib/lessons.py; nightshift-core/skill/nightshift-core/scripts/nslib/numbers.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/lessons/test_lesson_add.py | T1 | acceptance check 2 has passing tests; suite passes | S |
| T3 | Build lessons draft | build | nightshift-core/skill/nightshift-core/scripts/nslib/lessons.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/lessons/test_lessons_draft.py | T2 | acceptance check 3 has passing tests; suite passes | M |
| T4 | Show edits in the daily report and the weekly review | build | nightshift-core/skill/nightshift-core/scripts/nslib/report.py; nightshift-core/tests/report/test_report_edits.py | T3 | acceptance check 4 has passing tests; suite passes | S |
| T5 | Build lessons answer and apply, and withdraw edits on end | build | nightshift-core/skill/nightshift-core/scripts/nslib/lessons.py; nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/lessons/test_lessons_answer.py; nightshift-core/tests/apply/test_end_doc_edits.py | T3 | acceptance checks 5 and 6 have passing tests; suite passes | M |
| T6 | Write learning into the roles, replies and actions | doc | nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/replies.md; nightshift-core/skill/nightshift-core/actions.md | T4; T5 | acceptance check 7; role tests pass | S |
| T7 | Cover learning end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_learning.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T6 | acceptance check 8; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

All build tasks share nslib/lessons.py or follow it, so they run in order.

- Wave 1: T1.
- Wave 2: T2 (after S2 T3 and S7 T2 on numbers.py).
- Wave 3: T3.
- Wave 4, in parallel: T4 (report.py) and T5 (lessons.py, apply.py, ns.py); no shared file.
- Wave 5: T6.
- Wave 6: T7, the integration step.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 7 | 2 | 8h |
