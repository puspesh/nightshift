---
plan: approval-rules
version: 3
---

# S7 Approval rules: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). design.md "Order with other running work" says which tasks wait for another plan's merge.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the rule record, its ledger events and the cli contract | doc | nightshift-core/schemas/records/rule.json; nightshift-core/schemas/records/ledger-event.json; nightshift-core/skill/nightshift-core/templates/records/rule.md; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_rule_records.py | | acceptance check 1 for the schema, template and ledger fields; cli.md lists rule check and rule suspend; template tests pass | M |
| T2 | Build rule check, rule suspend, the rule change class and the review event | build | nightshift-core/skill/nightshift-core/scripts/nslib/rules.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/classify.py; nightshift-core/skill/nightshift-core/scripts/nslib/ledger.py; nightshift-core/schemas/records/ledger-event.json; nightshift-core/skill/nightshift-core/templates/records/ledger-event.md; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/tests/templates/test_rule_records.py; nightshift-core/tests/rules/** | T1 | acceptance checks 1 (change class) and 2, and the suspend half of 4, have passing tests; suite passes | M |
| T3 | Accept approvals under a rule, write rule events on apply and revoke | build | nightshift-core/skill/nightshift-core/scripts/nslib/ledger.py; nightshift-core/adapters/task_store/files/from_plan.py; nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/skill/nightshift-core/scripts/nslib/rules.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/docs/cli.md; nightshift-core/tests/rules/test_rule_approvals.py; nightshift-core/tests/apply/test_rule_events.py; nightshift-core/tests/rules/test_rule_revoke.py | T2 | acceptance checks 3 and the sample and revoke halves of 4 have passing tests; change apply writes one added or changed rule event per rule file with `change`, sourced from the change's ledger event, none for other changes and none twice, and `rule check` then finds the rule in force; rule revoke takes only the owner's card or message; suite passes | M |
| T4 | Add the steward's rules check | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_rules.py | T2 | acceptance check 5 has passing tests; suite passes | S |
| T5 | Write approving under a rule into the orchestrator, reviewer and steward text | doc | nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/reviewer.md; nightshift-core/skill/nightshift-core/replies.md; nightshift-core/skill/nightshift-core/roles/steward.md | T3; T4 | acceptance check 6; role tests pass | S |
| T6 | Cover rules end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_rules.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T5 | acceptance checks 7 and 8; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1 (coder), after S2 T1 (ledger-event.json, cli.md, formats.md).
- Wave 2: T2 (coder), after the other plans' tasks on ns.py, ledger.py and ledger-event.json. On docs/cli.md and docs/formats.md, whichever PR merges second merges the base in first. T2 adds the `review` ledger kind (decision D2), so T3, which also changes ledger.py, waits for it.
- Wave 3, in parallel: T3 (coder, after S4 T2 on from_plan.py, and after core-follow-ups-4 T5) and T4 (coder or the lead's subagent). They touch different files.
- Wave 4: T5, after the other plans' tasks on orchestrator.md and replies.md.
- Wave 5: T6, the integration step; its review covers S7 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 4 | 2 | 8h |
