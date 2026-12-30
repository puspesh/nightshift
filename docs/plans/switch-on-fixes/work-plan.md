---
plan: switch-on-fixes
version: 1
---

# Fixes from switching nightshift on: work plan

Paths are from the repo root. One branch and one PR per task into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Fix the skill text: ns.py lookup, approvals by id, schedules, apply step | doc | nightshift-core/skill/nightshift-core/SKILL.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/replies.md; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/docs/config.md | T4 | acceptance check 1 for gaps 1 (replies.md), 3, 5, 7, 8a and the withdraw step of 8b; role and template tests pass | S |
| T2 | Let a role be reached by the coordinator route | build | nightshift-core/schemas/records/common.json; nightshift-core/schemas/records/agents.json; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/templates/schedule-run.md; nightshift-core/skill/nightshift-core/actions.md; nightshift-core/docs/cli.md; nightshift-core/tests/ns/test_agents_route.py | | acceptance check 1 for gap 6, and 3; suite passes | M |
| T3 | Fix the steward's checkpoint and report | build | nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_report_confirmed.py | | acceptance check 1 for gaps 2 and 4, and 2; suite passes | S |
| T4 | Report setup to-dos whose check passes by itself | build | nightshift-core/skill/nightshift-core/scripts/nslib/setup_todos.py; nightshift-core/docs/cli.md; nightshift-core/tests/apply/test_setup_todos_checks.py | T2 | acceptance check 4; suite passes | M |
| T5 | Teach the development lead about ignored paths and fixed branches | doc | nightshift-core/types/development/roles/dev-lead.md; nightshift-core/types/development/roles/coder.md | | acceptance check 1 for gaps 9 and 10; type tests pass | S |
| T7 | Point the steward at the rule for replies without a number | doc | nightshift-core/skill/nightshift-core/roles/steward.md | T1; T3 | acceptance check 1 for gap 1 (steward.md cites replies.md) | S |
| T6 | Write the CHANGELOG entry and run the whole suite | check | nightshift-core/skill/nightshift-core/CHANGELOG.md | T1; T2; T3; T4; T5; T7 | one CHANGELOG entry under Unreleased; acceptance check 5 on the merged base branch | S |

## Graph

- Wave 1, in parallel: T2 (coder), T3 and T5 (lead's subagents). They touch different files.
- Wave 2: T4 (coder), after T2, because both touch docs/cli.md.
- Wave 3: T1 (lead's subagent), after T4, because it writes the withdraw step T4 enables.
- Wave 4: T7 (lead's subagent), after T1 and T3, because it cites the rule T1 writes and edits the file T3 edits.
- Wave 5: T6, the integration step.
- Every task has its own branch and PR (type principle D1). No two tasks that run at once touch the same file.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 3 | 4 | 2 | 6h |
