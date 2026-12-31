# Decisions: beads

## D1: replay a write-ahead journal on restore

- size: minor
- status: settled
- options: save a snapshot after each write and accept losing a write if the lead dies first; journal each write first and replay it on restore
- choice: journal first; on restore, replay only the uncovered entries on the restored generation's own line, and list every other uncovered entry as a conflict
- why: project files keep no history and a cloud container can be reclaimed at any time, so a write must survive the lead dying between it and its save. A journal file per write never collides; replaying only along one line, with each write applied only to the task version it read, applies each write at most once and never over newer work. It is the same for every factory.
- decided_by: dev-lead
- decided_at: 2026-12-31T04:17:13Z
- supersedes: none
- source: none

## D2: write every file once, in a new generation folder, checked by hash

- size: minor
- status: settled
- options: one snapshot file replaced on each save; a new generation folder per save, files written once under unique names, a manifest with hashes written last
- choice: a new generation folder per save, with a manifest written last
- why: the owner's rule is no data loss, no overwrite and no dirty reads. The shared folder lets a rename replace an existing file and showed a partial file to a reader during a write, so a replaced file could be lost or read half-written. Files written once under names no other writer uses can't overwrite each other, and readers that check the manifest's hashes never read a half-written save.
- decided_by: dev-lead
- decided_at: 2026-12-31T04:19:23Z
- supersedes: none
- source: none
