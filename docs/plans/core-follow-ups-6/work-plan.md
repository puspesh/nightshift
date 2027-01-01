---
plan: core-follow-ups-6
version: 1
---

# Core follow-ups 6: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Fix the relay and incident items | build | nightshift-core/relay/core.js; nightshift-core/relay/test/alert.test.js; nightshift-core/skill/nightshift-core/scripts/nslib/incidents.py; nightshift-core/skill/nightshift-core/scripts/nslib/triage.py; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/docs/cli.md; nightshift-core/tests/incidents/test_incidents.py; nightshift-core/tests/incidents/test_triage.py; nightshift-core/skill/nightshift-core/changelog.d/core-follow-ups-6-T1.md; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/schemas/records/status.json; nightshift-core/tests/ns/test_status.py | | acceptance check 1 has passing tests; suite passes | M |
| T2 | Fix the learning items | build | nightshift-core/skill/nightshift-core/scripts/nslib/lessons.py; nightshift-core/docs/formats.md; nightshift-core/tests/lessons/test_lessons_draft.py; nightshift-core/tests/lessons/test_lessons_answer.py; nightshift-core/skill/nightshift-core/changelog.d/core-follow-ups-6-T2.md; nightshift-core/skill/nightshift-core/scripts/nslib/plans.py | | acceptance check 2 has passing tests; suite passes | M |
| T3 | Steward, proposals and store read fixes | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/skill/nightshift-core/scripts/nslib/proposals.py; nightshift-core/skill/nightshift-core/scripts/nslib/host.py; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/adapters/code_host/github/adapter.py; nightshift-core/adapters/code_host/github/adapter.yaml; nightshift-core/schemas/adapters/code-host.schema.json; nightshift-core/adapters/task_store/beads/snapshot.py; nightshift-core/tests/task_store/beads/test_beads_reads.py; nightshift-core/tests/steward/test_steward.py; nightshift-core/tests/steward/test_proposals.py; nightshift-core/skill/nightshift-core/changelog.d/core-follow-ups-6-T3.md; nightshift-core/tests/host/test_precheck.py; nightshift-core/docs/adapters.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/docs/cli.md; nightshift-core/skill/nightshift-core/scripts/nslib/effects.py; nightshift-core/tests/host/test_after_rollback.py | T1; T2 | acceptance check 3 has passing tests; suite passes | M |
| T4 | Second task store: test clock, pushes, git address | build | nightshift-core/schemas/adapters/code-host.schema.json; nightshift-core/adapters/task_store/beads/other_writers.py; nightshift-core/adapters/task_store/beads/adapter.py; nightshift-core/adapters/task_store/beads/repo_home.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/adapters/code_host/github/adapter.yaml; nightshift-core/tests/task_store/beads/test_beads_repo_home.py; nightshift-core/tests/task_store/beads/conftest.py; nightshift-core/tests/task_store/beads/folder_double.py; nightshift-core/skill/nightshift-core/changelog.d/core-follow-ups-6-T4.md; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/docs/cli.md; nightshift-core/docs/adapters.md; nightshift-core/tests/task_store/beads/test_beads_other_writers.py; nightshift-core/tests/task_store/beads/test_beads_files_home.py | T3 | acceptance check 4; suite passes | M |
| T5 | Check the plan as a whole | check | nightshift-core/skill/nightshift-core/changelog.d/core-follow-ups-6-T5.md | T4 | acceptance check 5; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1 and T2 at once; they share no file.
- Wave 2: T3, after T1 and T2: it shares roles/orchestrator.md and docs/cli.md with T1, and it puts T2's conflict flags (item 9) into the steward report.
- Wave 3: T4, after T3, since both change the second task store.
- Wave 4: T5, the integration step.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 20h |
