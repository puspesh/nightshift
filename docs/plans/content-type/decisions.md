# Decisions: content-type

## D1: the content calendar is the calendar service role, not a connector

- size: minor
- status: settled
- options: a calendar connector named in the type (the sketch's form); the generic `calendar` service role from plan calendar
- choice: the service role, `tools.calendar: {role: calendar}`
- why: the owner asked for a calendar that works with several providers, starting with a basic one. A role with adapters lets a project switch from the files calendar to another provider by an approved `/factory` change, without touching the type.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:25:49Z
- supersedes: none
- source: none
