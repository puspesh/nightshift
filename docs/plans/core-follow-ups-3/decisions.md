# Decisions: core-follow-ups-3

## D1: replacing the published page's id is a deliberate step

- size: minor
- status: settled
- options: overwrite any recorded artifact id; refuse a different id unless `--replace` is given
- choice: refuse a different id unless `--replace` is given
- why: roles/orchestrator.md says to republish the same artifact and never a second one, so a different id is almost always a mistake; `--replace` keeps the rare real case (the artifact was deleted) possible without a hand edit.
- decided_by: dev-lead
- decided_at: 2026-12-30T17:58:00Z
- supersedes: none
- source: none

## D2: status publish leaves its trace in page.json, not the ledger

- size: minor
- status: settled
- options: a new ledger kind for the publish record; a note in the orchestrator's run record; two fields in page.json's `published` (`recorded_at`, `replaced`)
- choice: the two fields in page.json
- why: the ledger holds approvals, requests and effects, and recording an id is none of them, so a new kind would be added for a status field (type principle D2: one place for each fact). The orchestrator keeps no run record. The fields sit next to the id they describe, survive `status rebuild`, and show what `--replace` replaced. The writer check (orchestrator only) covers who.
- decided_by: dev-lead
- decided_at: 2026-12-30T18:02:00Z
- supersedes: none
- source: none
