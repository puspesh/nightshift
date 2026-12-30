# Decisions: status-generators

## D1: Stage times come from run record timelines

- size: minor
- status: settled
- options: the task store's own history; run record timelines
- choice: run record timelines
- why: every task store adapter keeps history its own way (or not at all), while run records are the core's own format and already log every stage change with its time. The median is then the same with any adapter.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:20:00Z
- supersedes: none
- source: none

## D2: A P-number is recorded with its own ledger event

- size: minor
- status: settled
- options: keep P-numbers only in releases.json; record each as a ledger event, as R-numbers are recorded in "asked" events
- choice: a ledger event per P-number, so `number` rebuilds from the ledger
- why: releases.json is derived and can be deleted; a number must never be reused, so it lives in the ledger like R-numbers.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:20:00Z
- supersedes: none
- source: none
