---
plan: core-follow-ups-4
version: 1
---

# Core follow-ups 4: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which files are shared with open PRs.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T3 | Count a size cell that isn't S, M or L as beyond the envelope | build | nightshift-core/skill/nightshift-core/scripts/nslib/plans.py; nightshift-core/tests/plans/test_envelope_sizes.py | | acceptance check 4 has passing tests; suite passes | S |
| T1 | Record the tapped card option on approvals and answers | build | nightshift-core/skill/nightshift-core/scripts/nslib/ledger.py; nightshift-core/schemas/records/ledger-event.json; nightshift-core/skill/nightshift-core/templates/records/ledger-event.md; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/schemas/records/steward-report.json; nightshift-core/skill/nightshift-core/templates/records/steward-report.md; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/ns/test_card_option.py | | acceptance check 1 has passing tests; check 3 for option; suite passes | M |
| T2 | Follow flagged approvals to their request and list check results | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/schemas/records/steward-report.json; nightshift-core/skill/nightshift-core/templates/records/steward-report.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/steward/test_followed_flags.py | T1; T5 | acceptance check 2 has passing tests; check 3 for events, followed, settled and the check results; suite passes | M |
| T5 | Read decisions files strictly: one title, and None only as a whole line | build | nightshift-core/skill/nightshift-core/scripts/nslib/rules.py; nightshift-core/docs/formats.md; nightshift-core/tests/rules/test_decisions_strict.py | T1 | acceptance check 5 has passing tests; suite passes | S |
| T4 | Write the CHANGELOG entry and check the whole | check | nightshift-core/skill/nightshift-core/CHANGELOG.md | T2; T3; T5 | acceptance check 6; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T3, at once. T1, after PR 150 (merged).
- Wave 2: T5, after T1 (formats.md).
- Wave 3: T2, after T1 (steward.py, steward.md, formats.md), after T5 (formats.md) and after PR 145 merges (steward.py, steward.md, cli.md, formats.md).
- Wave 4: T4, the integration step; its review covers the plan as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 8h |
