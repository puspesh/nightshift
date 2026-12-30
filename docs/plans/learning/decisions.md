# Decisions: learning

## D1: who gives L-numbers

- size: minor
- status: settled
- options: the orchestrator gives L-numbers when it posts the report; the steward gives them when it drafts
- choice: the steward, with `number give L --for <doc edit id> --hash H` when it saves a draft; the `asked` event for an L-number is the one `asked` the steward writes
- why: the report that shows the number is written by the steward and posted as written, so the orchestrator can't add numbers to it; the spec says so: "the orchestrator gives R-numbers when it raises a request to Puspesh, and the steward gives L-numbers when it drafts an edit".
- decided_by: dev-lead
- decided_at: 2026-12-30T16:48:00Z
- supersedes: none
- source: spec, "Ids are made without coordination" paragraph
