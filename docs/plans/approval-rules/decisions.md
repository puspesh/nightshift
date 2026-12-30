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
- options: read a note the lead writes in its run record; read an event each reviewer writes itself, bound to the frozen plan's hash
- choice: each reviewer records its own verdict as a ledger event of a new kind `review`, written with `ledger append review --factory F --hash H --set plan=<slug>/v<N> --set result=pass|fail`. H is the hash of the frozen copy (`v<N>/`) that `plan freeze` prints; the lead freezes the plan before asking for its review and gives the reviewer that hash, and the request's `hashes` later lists the same value. The ledger refuses a `review` whose writer isn't a reviewer kind of that factory in status/agents.json. `rule check` reads only `review` events for the request's factory, plan and hash. For each role, its latest event counts, so a pass followed by a fail from the same reviewer is a fail. Only roles whose latest result is pass count as passing reviews. The plan's reviewer is the role of the first such event, and a fresh reviewer is any other role with one. Each model, the lead's included, comes from status/agents.json, ended agents included. The condition fails when there is no passing review, no fresh reviewer, a role missing from agents.json, a review for another factory, plan or hash, or a fresh reviewer whose model equals the lead's or the plan reviewer's.
- why: a lead's note would let a lead vouch for its own plan, and that plan would then skip the owner's card. An event the reviewer writes itself, tied to the exact frozen plan, is checked by code like every other condition and works for any factory. Its limit is the core's usual one: the writer's role comes from the `--role` its own run passes, as for every ledger writer rule. roles/reviewer.md states the step in T5.
- decided_by: dev-lead
- decided_at: 2026-12-30T17:45:00Z
- supersedes: none
- source: none
