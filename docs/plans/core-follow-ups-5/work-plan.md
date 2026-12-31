---
plan: core-follow-ups-5
version: 1
---

# Core follow-ups 5: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). Nothing starts until the owner approves the plan.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Make steward check match the run, group flags by source, cap requests | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/schemas/config/nightshift.schema.json; nightshift-core/docs/config.md; nightshift-core/tests/steward/test_steward_requests.py | | acceptance check 1 has passing tests; suite passes | M |
| T2 | Cite and read card taps as the approval's source | build | nightshift-core/skill/nightshift-core/scripts/nslib/ledger.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/schemas/records/common.json; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/replies.md; nightshift-core/docs/formats.md; nightshift-core/tests/steward/test_card_taps.py | T1 | acceptance check 2 has passing tests; suite passes | M |
| T3 | Keep proposals in scope, make the daily report plain, accept old versions | build | nightshift-core/skill/nightshift-core/scripts/nslib/proposals.py; nightshift-core/skill/nightshift-core/scripts/nslib/report.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/skill/nightshift-core/scripts/nslib/effects.py; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/schemas/records/daily-report.json; nightshift-core/docs/formats.md; nightshift-core/tests/steward/test_followups_5.py; nightshift-core/tests/report/test_report_plain.py | T2 | acceptance check 3 has passing tests; suite passes | L |
| T4 | Fix the held small gaps and a second factory of one type | build | nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/skill/nightshift-core/scripts/nslib/records.py; nightshift-core/skill/nightshift-core/scripts/nslib/hashing.py; nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/skill/nightshift-core/scripts/nslib/rules.py; nightshift-core/skill/nightshift-core/scripts/nslib/lessons.py; nightshift-core/types/content/roles/content-lead.md; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/docs/adapters.md; nightshift-core/skill/nightshift-core/templates/plan/work-plan.md; nightshift-core/tools/package.py; nightshift-core/skill/nightshift-core/changelog.d/README.md; nightshift-core/tests/config/test_followups_5.py; nightshift-core/tests/e2e/test_package.py | | acceptance check 4 has passing tests; suite passes | M |
| T5 | Check the whole and write the change entry | check | nightshift-core/skill/nightshift-core/changelog.d/core-follow-ups-5-T5.md | T3; T4 | acceptance check 5; one change entry file; whole suite passes on the merged base branch | S |

## Graph

- Wave 1, in parallel: T1 and T4; they touch different files.
- Wave 2: T2, after T1 (the confirmation path T1 counts).
- Wave 3: T3, after T2 (steward.py again).
- Wave 4: T5, the integration step; its review covers the plan as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 12h |
