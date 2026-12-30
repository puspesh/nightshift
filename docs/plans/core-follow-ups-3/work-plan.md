---
plan: core-follow-ups-3
version: 1
---

# Core follow-ups 3: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which files are shared with held PRs.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Build status publish | build | nightshift-core/skill/nightshift-core/scripts/nslib/page.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/docs/cli.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/tests/page/test_publish.py | | acceptance check 1 has passing tests; check 3 for publishing; suite passes | S |
| T2 | Store transitory agents' deadlines and show them in health | build | nightshift-core/schemas/records/agents.json; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/scripts/nslib/page.py; nightshift-core/control-page/state.js; nightshift-core/docs/cli.md; nightshift-core/docs/formats.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/tests/page/test_agent_deadline.py; nightshift-core/tests/control_page/test_state.py | T1 | acceptance check 2 has passing tests; check 3 for deadlines; suite passes | M |
| T3 | Write the CHANGELOG entry and check the whole | check | nightshift-core/skill/nightshift-core/CHANGELOG.md | T2 | acceptance check 4; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1.
- Wave 2: T2, after T1 (page.py, cli.md, orchestrator.md).
- Wave 3: T3, the integration step; its review covers the plan as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 1 | 3 | 2 | 8h |
