---
plan: factory-end
version: 1
---

# S3 Temporary factories, end and remove: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the end block and the end-check contract | doc | nightshift-core/schemas/records/change.json; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_end_records.py | | the end block and remove record have filled examples that validate; cli.md lists factory end-check and the end and remove changes | M |
| T2 | Build end and remove in the change path | build | nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/skill/nightshift-core/scripts/nslib/classify.py; nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/tests/apply/test_end.py; nightshift-core/tests/apply/test_remove.py | T1 | acceptance checks 1 to 4 and 6 have passing tests; commands/factory.md describes end and remove; suite passes | L |
| T3 | Build factory end-check for temporary factories | build | nightshift-core/skill/nightshift-core/scripts/nslib/endcheck.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/apply/test_end_check.py | T1 | acceptance check 5 for end-check has passing tests; suite passes | M |
| T4 | Write the end steps into the roles and the steward | build | nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_end_condition.py | T2; T3 | acceptance checks 5 (steward flag) and 7; suite passes | M |
| T5 | Cover ending a temporary factory end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_factory_end.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T4 | acceptance checks 8 and 9; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1, once S1's T1 and S2's T1 are merged.
- Wave 2, in parallel: T2 (coder, L, with subagents) and T3 (coder). They touch different files; T3 touches ns.py only for its dispatcher line, after S1's T2 and S2's T4.
- Wave 3: T4 (coder), after the other plans' tasks on its files.
- Wave 4: T5 (lead's subagent), the integration step; its review covers S3 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 3 | 4 | 2 | 8h |
