---
plan: other-model
version: 1
---

# S9 Another model tool: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the ask-model contract | doc | nightshift-core/docs/cli.md; nightshift-core/docs/adapters.md; nightshift-core/schemas/records/run-record.json | | acceptance check 1 for cli.md and adapters.md; run-record other_model_calls gains adapter and effect | S |
| T2 | Build ask-model with its checks, effect steps and logging | build | nightshift-core/registry/effects/other_model_request.yaml; nightshift-core/skill/nightshift-core/scripts/nslib/other_model.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/other_model/** | T1 | acceptance checks 2 and 3 have passing tests; suite passes | M |
| T3 | Add the first other-model adapter | build | nightshift-core/adapters/other_model/openai/adapter.yaml; nightshift-core/adapters/other_model/openai/adapter.py; nightshift-core/tests/adapters/other_model/** | T1 | acceptance checks 1 (manifest) and 4 have passing tests; suite passes | S |
| T4 | Write when a lead may ask into the role text | doc | nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/actions.md | T2 | acceptance check 5; role tests pass | S |
| T5 | Cover asking end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_other_model.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T3; T4 | acceptance checks 6 and 7; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1 (coder), after the other plans' tasks on cli.md.
- Wave 2, in parallel: T2 (coder, after the other plans' tasks on ns.py) and T3 (coder). They touch different files.
- Wave 3: T4, after S3 T4 on lead.md.
- Wave 4: T5, the integration step; its review covers S9 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 3 | 2 | 8h |
