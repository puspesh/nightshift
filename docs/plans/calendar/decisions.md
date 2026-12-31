# Decisions: calendar

## D1: the first provider stores one record file per entry

- size: minor
- status: settled
- options: a local database file; one JSON file per calendar; one record file per entry in project files
- choice: one record file per entry, the `files` task store's layout
- why: a database that needs fsync failed on the project files mount in an earlier test, and one file per calendar loses an entry when two writes cross (last write wins). Per-entry files work on the mount, are readable without code, and reuse the core's record writer. The owner's "local db maybe" left the storage open.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:30:00Z
- supersedes: none
- source: none

## D2: writes to a shared calendar wait for its own effect type

- size: minor
- status: settled
- options: treat every calendar write as internal; class writes by the adapter's `shared` capability, and refuse shared writes until an effect type exists
- choice: class by `shared`; refuse shared writes until a later plan adds the effect type
- why: the owner's rule (Nov 24) is that shared writes always need approval. A files calendar is internal like the task store; an outside calendar people see is not, so its adapter's plan must add the effect type before writes are allowed.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:30:00Z
- supersedes: none
- source: none

## D3: one writer per calendar

- size: minor
- status: settled
- options: any role of the factory writes; only the lead of the area whose scope holds the calendar writes
- choice: only that lead writes; any role of the factory reads
- why: the same single-writer rule as the task store and status files keeps two sessions from overwriting each other, and keeps every change traceable to one role.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:30:00Z
- supersedes: none
- source: none
