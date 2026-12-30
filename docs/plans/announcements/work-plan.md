---
plan: announcements
version: 1
---

# S1 Announcements: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (D1), reviewed by the factory's reviewer on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the announcement and ack records and the cli contract | doc | nightshift-core/schemas/records/announcement.json; nightshift-core/schemas/records/ack.json; nightshift-core/schemas/records/ledger-event.json; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/skill/nightshift-core/templates/records/announcement.md; nightshift-core/skill/nightshift-core/templates/records/ack.md; nightshift-core/tests/templates/** | | each new schema has a filled example that validates; ledger kind announcement with action sent or resent or ended; cli.md lists every announce subcommand with its exit codes as design.md says; template tests pass | M |
| T2 | Build the announce command | build | nightshift-core/skill/nightshift-core/scripts/nslib/announce.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/tests/announce/** | T1 | acceptance checks 1 to 4 each have a passing test; ns.py dispatches announce to nslib.announce; suite passes | M |
| T3 | Hold effects during a freeze | build | nightshift-core/skill/nightshift-core/scripts/nslib/effects.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/tests/effects/test_freeze.py; nightshift-core/tests/ns/test_status_freeze.py | T2 | acceptance check 5 has passing tests; suite passes | M |
| T4 | Write the announcement steps into the skill's roles and actions | doc | nightshift-core/skill/nightshift-core/actions.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/roles/worker.md; nightshift-core/skill/nightshift-core/roles/reviewer.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/templates/records/brief.md; nightshift-core/skill/nightshift-core/CHANGELOG.md | T1 | acceptance check 6; each rule written once; role tests in tests/roles pass | M |
| T5 | Add the steward's announcement findings | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_announcements.py | T2 | acceptance check 7 has passing tests; suite passes | S |
| T6 | Cover the announcement flow end to end | check | nightshift-core/tests/e2e/test_announcements.py | T3; T4; T5 | acceptance checks 8 and 9; whole suite passes on the merged base branch | M |

## Graph

- Wave 1: T1.
- Wave 2, in parallel: T2 (command) and T4 (role text). They touch different files.
- Wave 3, in parallel: T3 (freeze) and T5 (steward, S size, the lead's subagent). Both use T2's reader; they touch different files.
- Wave 4: T6, the integration step. Its review covers S1 as a whole.

Each task is reviewed on its own PR before its merge; T6's review is the review of the whole.

## Envelope

At most 2 coders and the reviewer at once. Threads in total: 5 coders (T1, T2, T3, T4, T6) and 1 reviewer; T5 runs as the lead's subagent. Well inside the factory's envelope (4 at once, 12 a day, largest plan L, 2 rounds, 8 hours).

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 3 | 6 | 2 | 8h |
