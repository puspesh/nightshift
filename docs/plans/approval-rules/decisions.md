# Decisions: approval-rules

## D1: the rule's reviewer condition is checked from the run records

- size: minor
- status: settled
- options: trust the lead to start a reviewer on another model; check the models the plan's lead and reviewer ran on, from their run records
- choice: check it: `rule check` reads the models from the run records of the plan's lead and its reviewer, and fails when they are the same
- why: the spec's rule names "a fresh reviewer on a different model"; a condition that only the lead asserts would not be checked by code like the others.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:58:00Z
- supersedes: none
- source: none
