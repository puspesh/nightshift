# Decisions: card-plans

## D1: tasks from-plan refuses a frozen card plan with no approval for its hashes

- size: minor
- status: settled
- options: trust the lead to run from-plan only after approval; check the ledger for an approval event whose hashes match the frozen files
- choice: check the ledger, in from-plan, for card plans only
- why: a merged plan proves its own approval by its merge commit; a project-files plan has no such proof, and from-plan is the one door every task goes through.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:30:00Z
- supersedes: none
- source: none
