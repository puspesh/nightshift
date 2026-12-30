# Decisions: card-plans

## D1: tasks from-plan refuses a frozen card plan with no approval for its hashes

- size: minor
- status: superseded by D2
- options: trust the lead to run from-plan only after approval; check the ledger for an approval event whose hashes match the frozen files
- choice: check the ledger, in from-plan, for card plans only
- why: a merged plan proves its own approval by its merge commit; a project-files plan has no such proof, and from-plan is the one door every task goes through.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:10:00Z
- supersedes: none
- source: none

## D2: from-plan asks for an approval event only when the plan needs approval

- size: minor
- status: settled
- options: keep D1 for every card plan; require the approval event only when the plan needs one
- choice: require it only when the plan needs approval: the factory's effective `mode` is `hands-on`, the plan's envelope table goes beyond the factory's envelope, or a `for: plan` request exists for these hashes (the lead asked, for example because the plan touches a guardrail). Otherwise the frozen copy and the lead's logged start decision are the record, as for an automatic factory's plans in the spec ("mode: automatic: plans inside the envelope start") and lead.md "When it may start without approval".
- why: D1 alone would stop an automatic factory with a card plan home (the content type) from ever starting a plan without the owner. Found by the reviewer's drift check of PR 101.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:20:00Z
- supersedes: D1
- source: reviews/verdicts.md, PR 101 round 1
