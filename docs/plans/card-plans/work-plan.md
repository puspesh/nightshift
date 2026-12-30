---
plan: card-plans
version: 1
---

# S4 Non-code plans approved on a card: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Build plan freeze and plan check | build | nightshift-core/skill/nightshift-core/scripts/nslib/plans.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/docs/cli.md; nightshift-core/docs/formats.md; nightshift-core/tests/plans/** | | acceptance checks 1, 2 and 6 have passing tests; suite passes | M |
| T2 | Validate card plan homes and frozen task tables | build | nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/adapters/task_store/files/from_plan.py; nightshift-core/docs/config.md; nightshift-core/tests/validate/test_plan_home_card.py; nightshift-core/tests/adapters/task_store/test_from_plan_card.py | T1 | acceptance checks 4 and 5 have passing tests; suite passes | M |
| T3 | Write the plan check into the orchestrator and lead text | doc | nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/replies.md; nightshift-core/skill/nightshift-core/roles/lead.md | T1 | acceptance check 3; role tests pass | S |
| T4 | Cover a card plan end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_card_plans.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T2; T3 | acceptance checks 7 and 8; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1 (coder), after the other plans' tasks on ns.py, cli.md and formats.md.
- Wave 2, in parallel: T2 (coder) and T3 (lead's subagent). They touch different files.
- Wave 3: T4 (lead's subagent), the integration step; its review covers S4 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 3 | 2 | 6h |
