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
