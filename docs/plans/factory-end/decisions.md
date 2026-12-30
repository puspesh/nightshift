# Decisions: factory-end

## D1: End is a change with an end block, like pause

- size: minor
- status: settled
- options: a separate shutdown command with its own record; a change with an `end` block built at propose time
- choice: a change with an `end` block, applied by the change path's step list
- why: the change path already gives a card with a hash, steps that are safe to repeat and `change resume`. Pause works this way. The owner then approves exactly the list that will be acted on.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:25:00Z
- supersedes: none
- source: none
