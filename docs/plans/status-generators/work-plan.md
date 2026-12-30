---
plan: status-generators
version: 1
---

# S2 Status generators: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). "Order with other running work" in design.md says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define flow.json and releases.json and the cli contract | doc | nightshift-core/schemas/records/flow.json; nightshift-core/schemas/records/releases.json; nightshift-core/schemas/records/ledger-event.json; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_status_generator_records.py | | each new schema has a filled example that validates; the P-number ledger event is defined; cli.md lists flow and releases and number give P; template tests pass | M |
| T2 | Build the flow generator with stage times | build | nightshift-core/skill/nightshift-core/scripts/nslib/flow.py; nightshift-core/tests/flow/** | T1 | acceptance checks 1 to 4 have passing tests; suite passes | M |
| T3 | Build the releases generator and P-numbers | build | nightshift-core/skill/nightshift-core/scripts/nslib/releases.py; nightshift-core/skill/nightshift-core/scripts/nslib/numbers.py; nightshift-core/tests/releases/** | T1 | acceptance checks 5 and 6 have passing tests; suite passes | M |
| T4 | Wire both into ns.py, status rebuild and the orchestrator | build | nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/docs/cli.md; nightshift-core/tests/ns/test_rebuild_generators.py | T2; T3 | acceptance check 7; suite passes | S |
| T5 | Cover both end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_status_generators.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T4 | acceptance checks 8 and 9; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1, once announcements/v2/T1 is merged.
- Wave 2, in parallel: T2 and T3 (coders). They touch different files.
- Wave 3: T4 (lead's subagent), once T2 and T3 and the other plans' tasks named in design.md are merged.
- Wave 4: T5 (lead's subagent), the integration step; its review covers S2 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 3 | 2 | 8h |
