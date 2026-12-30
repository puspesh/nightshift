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

## D2: final report as its own file

- size: minor
- status: settled
- options: append the report to the last run record; write factories/<name>/final-report.md before the archive move
- choice: final-report.md, archived with the run records
- why: the spec says only "End its agents and write a final report"; run records keep one writer (the lead), and the lead is already ended at that step.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:36:00Z
- supersedes: none
- source: none

## D3: status.py change in T2

- size: minor
- status: settled
- options: leave the steward's schedules to the remove step only; keep them off in build_schedules after a remove
- choice: build_schedules keeps them off after an applied remove, until a later init clears it
- why: acceptance check 6 needs no schedule on after remove, and status rebuild would otherwise switch them back on.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:36:00Z
- supersedes: none
- source: none

## D4: one base merge without trailers

- size: minor
- status: settled
- options: rewrite the task branch; keep the commit with this note
- choice: keep merge commit 9119a3613d163ffbcc718cee2bb8830564880d32 as is
- why: rewriting a pushed branch costs more than the gap; the rule that merges carry trailers is written down by core-follow-ups D1 and its T4.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:36:00Z
- supersedes: none
- source: none
