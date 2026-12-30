# Decisions: other-model

## D1: the prompt check matches records by their markers, not by reading the ledger

- size: minor
- status: settled
- options: compare the prompt with every ledger event, run record and checkpoint; refuse a prompt that carries their front matter markers (`kind:` with a ledger kind, `run:` front matter, run and event ids)
- choice: match markers and ids
- why: the spec's rule is "never the ledger or run records"; markers and ids catch a quoted record without reading the whole ledger on every call, and the run record logs exactly what was sent, so a miss stays visible.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:03:00Z
- supersedes: none
- source: none

## D2: each call to another model is an effect

- size: minor
- status: settled
- options: call the adapter directly and log it in the run record; go through the effect steps as docs/adapters.md requires for a request that spends money
- choice: the effect steps, with a new registry type `other_model_request`, auto only where the owner grants it with the tool
- why: the core's adapter rule already says a request to another model that spends money is called only from an effect's done step; keeping that rule means the ledger, the steward's checks and approvals cover these calls like any other effect. Found by the reviewer's drift check of this plan.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:06:00Z
- supersedes: none
- source: none
