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
