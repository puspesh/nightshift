# Decisions: approval-rules

## D1: the rule's fresh-reviewer condition is checked from the run records

- size: minor
- status: settled
- options: trust the lead to start a fresh reviewer; check from run records that a reviewer other than the plan's own reviewer checked the plan, on a model different from both the lead's and the plan reviewer's
- choice: check it: `rule check` reads the run records of the plan's lead, its reviewer and the fresh reviewer, and fails when there is no fresh reviewer or its model matches either
- why: the spec's rule names "a fresh reviewer on a different model from the lead and its reviewer", an extra safeguard beyond P9; a condition that only the lead asserts would not be checked by code like the others.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:58:00Z
- supersedes: none
- source: none

## D2: where rule check reads the fresh-reviewer evidence

- size: minor
- status: settled
- options: add a structured reviewer field to run records; read one fixed note form in the lead's run record timeline, with each model taken from the agents list
- choice: the lead's run records for the plan hold each review as a timeline note in one fixed form, defined once in rules.py (`plan review: <role> passed`). The first role named that way is the plan's reviewer, and any other is a fresh reviewer. Each model, the lead's included, comes from status/agents.json, ended agents included. Each named reviewer must be a reviewer kind there. The condition fails when there is no record, no fresh reviewer, a role is missing or isn't a reviewer, or a fresh reviewer's model equals the lead's or the plan reviewer's.
- why: run records hold no model, and models live only in the agents list that the orchestrator writes. This keeps D1's check in code without a schema change. roles/lead.md states the note form in T5.
- decided_by: dev-lead
- decided_at: 2026-12-30T17:31:00Z
- supersedes: none
- source: none
