---
plan: steward-full
version: 3
---

# S11 Steward in full: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). A coder thread may take more than one task in turn, so the envelope's thread total stays 9 for 11 tasks.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define AUDIT.md, the new checks, the two settings and the proposal forms | doc | nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/schemas/config/factory-type.schema.json; nightshift-core/schemas/config/definition.schema.json; nightshift-core/schemas/records/steward-report.json; nightshift-core/schemas/records/weekly-review.json; nightshift-core/docs/adapters.md; nightshift-core/schemas/adapters/code-host.schema.json; nightshift-core/tests/templates/test_steward_full_records.py | | acceptance check 1; template tests pass | S |
| T9 | Add the four read-only code host operations to the first adapter | build | nightshift-core/adapters/code_host/github/adapter.py; nightshift-core/adapters/code_host/github/adapter.yaml; nightshift-core/tests/adapters/code_host/test_read_operations.py | T1 | the operations part of acceptance check 6 has passing tests (fake HTTP only); suite passes | S |
| T2 | Build audit build | build | nightshift-core/skill/nightshift-core/scripts/nslib/audit.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/audit/test_audit.py | T1 | acceptance check 2 has passing tests; suite passes | S |
| T3 | Build the four new checks | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_new_checks.py | T1; T9 | acceptance check 3 has passing tests; suite passes | M |
| T4 | Count verified runs and propose auto | build | nightshift-core/skill/nightshift-core/scripts/nslib/auto.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_auto.py | T3 | acceptance check 4 has passing tests; suite passes | M |
| T5 | File work proposals | build | nightshift-core/skill/nightshift-core/scripts/nslib/proposals.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_proposals.py | T4; T9 | acceptance check 5 has passing tests; suite passes | M |
| T6 | Add the cleanups check and the weekly review sections | build | nightshift-core/skill/nightshift-core/scripts/nslib/report.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/report/test_weekly_steward.py; nightshift-core/tests/steward/test_cleanups.py | T5 | acceptance check 6 has passing tests; suite passes | S |
| T7 | Write the steward's duties into the roles | doc | nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/lead.md | T2; T5; T6 | acceptance check 7; role tests pass | S |
| T10 | Match proposal duplicates by content and block taken work | build | nightshift-core/skill/nightshift-core/scripts/nslib/proposals.py; nightshift-core/docs/formats.md; nightshift-core/tests/steward/test_proposals.py; nightshift-core/tests/steward/test_proposal_duplicates.py | T5 | the duplicate part of acceptance check 5 as D2 sets it has passing tests; suite passes | S |
| T11 | Never list a default or base branch as a cleanup | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_cleanups_protected.py | T6 | the protected-branch part of acceptance check 6 as D3 sets it has passing tests; suite passes | S |
| T8 | Cover a steward day end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_steward_full.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T7; T10; T11 | acceptance check 8; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1.
- Wave 2, in parallel: T9 (the code host adapter) and T2 (audit.py, ns.py); no shared file.
- Wave 3: T3 (steward.py, after T9).
- Wave 4: T4 (after T3 on steward.py).
- Wave 5: T5 (steward.py).
- Wave 6: T6 (steward.py and report.py, after S10 T4 on report.py).
- Wave 7: T7.
- T10 (proposals.py and formats.md only), after T5, in parallel with T6 and T7: no shared file.
- T11 (steward.py), after T6, in parallel with T7 and T10: no shared file.
- Wave 8: T8, the integration step, after T7, T10 and T11.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 9 | 2 | 8h |
