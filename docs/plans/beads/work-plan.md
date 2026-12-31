---
plan: beads
version: 1
---

# Beads task store adapter: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). Nothing starts until the owner answers O1 and O2 and approves the plan. If the owner picks another option, the lead changes the design before the plan is frozen, and the reviewer confirms it. T2 waits for the owner's setup step that adds the pinned Beads to the cloud environment.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the Beads store's home, snapshot and journal | doc | nightshift-core/docs/adapters.md; nightshift-core/docs/config.md; nightshift-core/schemas/adapters/task-store.schema.json; nightshift-core/schemas/config/nightshift.schema.json; nightshift-core/tests/config/test_beads_config.py | | acceptance check 1 has passing tests; suite passes | S |
| T2 | Build the Beads adapter with the project files home | build | nightshift-core/adapters/task_store/beads/adapter.yaml; nightshift-core/adapters/task_store/beads/adapter.py; nightshift-core/adapters/task_store/beads/snapshot.py; nightshift-core/tests/task_store/beads/conftest.py; nightshift-core/tests/task_store/beads/test_beads_files_home.py; nightshift-core/tests/task_store/beads/test_beads_crash.py; nightshift-core/tests/task_store/beads/test_beads_no_overwrite.py; nightshift-core/tests/task_store/beads/test_beads_reads.py; nightshift-core/tests/task_store/beads/folder_double.py | T1 | acceptance checks 2 to 8 have passing tests; suite passes | L |
| T3 | Add the repo home, tested against a local bare remote | build | nightshift-core/adapters/task_store/beads/repo_home.py; nightshift-core/tests/task_store/beads/test_beads_repo_home.py | T2 | acceptance check 9 has passing tests; suite passes | S |
| T4 | Route task commands through the chosen store and add migrate | build | nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/skill/nightshift-core/scripts/nslib/setup_todos.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/docs/cli.md; nightshift-core/tests/task_store/test_store_routing.py | T2 | the store half of acceptance check 10 has passing tests; suite passes | M |
| T5 | Cover a lead crash and replacement end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_beads.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T3; T4 | acceptance check 10; one CHANGELOG entry under Unreleased naming test 5 as the check left; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1.
- Wave 2: T2, after T1.
- Wave 3, in parallel: T3 and T4, after T2; they touch different files.
- Wave 4: T5, the integration step; its review covers S8 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 16h |
