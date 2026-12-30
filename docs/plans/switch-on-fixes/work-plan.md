---
plan: switch-on-fixes
version: 1
---

# Fixes from switching nightshift on: work plan

Paths are from the repo root. One branch and one PR per task into `nightshift-core` (D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Fix the skill text for ns.py lookup, approvals, schedules and the apply step | doc | nightshift-core/skill/nightshift-core/SKILL.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/replies.md; nightshift-core/skill/nightshift-core/commands/factory.md; nightshift-core/docs/config.md; nightshift-core/skill/nightshift-core/CHANGELOG.md | | acceptance check 1 for gaps 3, 5, 7 and 8a; role and template tests pass | S |
| T2 | Let a role be reached by the coordinator route | build | nightshift-core/schemas/records/common.json; nightshift-core/schemas/records/agents.json; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/templates/schedule-run.md; nightshift-core/skill/nightshift-core/actions.md; nightshift-core/tests/ns/test_agents_route.py | | acceptance checks 1 for gap 6 and 3; suite passes | M |
| T3 | Fix the steward's approval rule, checkpoint and report | build | nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_report_confirmed.py | | acceptance checks 1 for gaps 1, 2 and 4, and 2; suite passes | S |
| T4 | Close setup to-dos whose check passes by itself | build | nightshift-core/skill/nightshift-core/scripts/nslib/setup_todos.py; nightshift-core/tests/apply/test_setup_todos_checks.py | | acceptance check 4; suite passes | M |
| T5 | Teach the development lead about ignored paths and fixed branches | doc | nightshift-core/types/development/roles/dev-lead.md; nightshift-core/types/development/roles/coder.md | | acceptance check 1 for gaps 9 and 10; type tests pass | S |

## Graph

- One wave: all five touch different files and run in parallel. T1, T3 and T5 are S size and go to the lead's subagents; T2 and T4 are coder threads.
- No integration step is needed beyond each PR's review, because no two tasks touch the same file; the last merge runs the whole suite (acceptance check 5).

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 3 | 3 | 2 | 6h |
