# Decisions: core-follow-ups-5

## D1: confirm card approvals from the tap message

- size: minor
- status: settled
- options: keep confirming card approvals from the orchestrator's record of the option; cite the tap's own message and have the steward read it
- choice: cite the tap message as the approval's one source (kind tap, id the tap's message id) and have the steward read it by id, taking the card's id from the tap
- why: each tap is its own project-chat message with the chooser, the card's id and the option, so the steward can check the owner's word at its source, as it does for typed messages. That ends the daily second-run flag for every card approval and works the same in every factory.
- decided_by: dev-lead
- decided_at: 2026-12-31T04:25:09Z
- supersedes: none
- source: none

## D2: a 25-line daily report, plain words only

- size: minor
- status: settled
- options: keep 15 lines of ids; 25 lines of plain words with PR links, the rest in the control page
- choice: Needs you and Doc edits stay outside the limit and are never cut; 25 lines for the other parts together, each line in plain words with its link, the rest as "and N more in the control page"
- why: the owner asked for more detail about PRs and tasks than ids (31 Dec). Plain words with links take more room than ids, and grouping by plan keeps it short. The limit stays, so the report stays one read.
- decided_by: dev-lead
- decided_at: 2026-12-31T04:30:16Z
- supersedes: none
- source: none
