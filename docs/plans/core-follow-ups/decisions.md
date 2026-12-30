# Decisions: core-follow-ups

## D1: merge commits an agent makes carry the trailers

- size: minor
- status: settled
- options: trailers only on commits with content; trailers on every agent commit, merges included
- choice: every agent commit, merges of the base into a task branch included
- why: the spec says every agent commit carries a Nightshift-Run trailer, which is how agent work is told apart from the owner's; a merge without one reads as the owner's own.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:13:00Z
- supersedes: none
- source: none

## D2: plan graph belongs to this plan

- size: minor
- status: settled
- options: leave it with S4 (out of its scope); add it here
- choice: build it here, as T5
- why: the spec's plan format has the lead generate the Graph section with ns.py from Tasks, for every plan, not only card plans; no stage-2 item names it, and it is small.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:13:00Z
- supersedes: none
- source: none
