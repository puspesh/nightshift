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
