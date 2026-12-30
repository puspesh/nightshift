# Decisions: core-follow-ups-2

## D1: report schedules only from an applied change

- size: minor
- status: settled
- options: list a report schedule whenever its time is set; list it only after an applied change switched it on
- choice: only after an applied change switched it on (init counts)
- why: the owner approves every schedule; a time already in an older project's config was approved before the report existed, so a new skill version must not turn it into a running schedule by itself.
- decided_by: dev-lead
- decided_at: 2026-12-30T16:36:00Z
- supersedes: none
- source: none

## D2: after a remove, report schedules stay listed but off

- size: minor
- status: settled
- options: drop the schedules from schedules.json after /factory remove; keep the ones an applied change switched on, listed with on false
- choice: keep them listed with on false; acceptance check 1's "after /factory remove, none" means none switched on
- why: factory-end D3 already keeps ended schedules visible but off, so the steward's schedule check and the control page can see they were turned off rather than never set; one rule for every schedule (D2 of the principles).
- decided_by: dev-lead
- decided_at: 2026-12-30T17:13:00Z
- supersedes: none
- source: none
