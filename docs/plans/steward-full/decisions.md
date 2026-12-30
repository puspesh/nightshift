# Decisions: steward-full

## D1: cleanups are owner to-dos, not agent deletions

- size: minor
- status: settled
- options: an effect type that deletes a branch or draft after the owner's approval; an owner to-do with the command to run by hand
- choice: an owner to-do
- why: the spec says "Puspesh approves deletions" and nothing needs deleting fast; a to-do adds no effect type, no undo question and no new grant.
- decided_by: dev-lead
- decided_at: 2026-12-30T16:58:00Z
- supersedes: none
- source: spec, "The steward: the orchestrator's helper": "Proposes cleanups such as old branches and drafts. Puspesh approves deletions."
