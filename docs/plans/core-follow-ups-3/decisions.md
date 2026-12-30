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
