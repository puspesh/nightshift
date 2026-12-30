---
plan: announcements
version: 2
---

# S1 Announcements: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed by the factory's reviewer on another model (P9), at most 2 rounds (P8). Version 2: see "Changes from version 1" in design.md.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the announcement and ack records and the cli contract | doc | nightshift-core/schemas/records/announcement.json; nightshift-core/schemas/records/ack.json; nightshift-core/schemas/records/ledger-event.json; nightshift-core/docs/formats.md; nightshift-core/docs/cli.md; nightshift-core/skill/nightshift-core/templates/records/announcement.md; nightshift-core/skill/nightshift-core/templates/records/ack.md; nightshift-core/skill/nightshift-core/templates/records/ledger-event.md; nightshift-core/tests/templates/** | | each new schema has a filled example that validates; ack records are one per thread with thread required and named by it as design.md says; ledger kind announcement with action sent or resent or ended; cli.md lists every announce subcommand with the exit codes design.md gives and the error code frozen; template tests pass | M |
| T2 | Build the announce command and enable it in the skill text | build | nightshift-core/skill/nightshift-core/scripts/nslib/announce.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/actions.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/tests/announce/** | T1 | acceptance checks 1 to 4 each have a passing test; ns.py dispatches announce to nslib.announce; actions.md "announce" and orchestrator.md step 4 describe sending, resending, flagging and the subagent rule, and nothing says not enabled; suite passes | M |
| T3 | Hold effects during a freeze | build | nightshift-core/skill/nightshift-core/scripts/nslib/effects.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/docs/cli.md; nightshift-core/tests/effects/test_freeze.py; nightshift-core/tests/ns/test_status_freeze.py | T2 | acceptance check 5 has passing tests, including extra key fields; docs/cli.md describes the frozen refusal; suite passes | M |
| T4 | Write the read and ack step into every role | doc | nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/roles/worker.md; nightshift-core/skill/nightshift-core/roles/reviewer.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/skill/nightshift-core/templates/records/brief.md | T2 | acceptance check 6 for these files; each rule written once, citing actions.md; role tests in tests/roles pass | S |
| T5 | Add the steward's announcement findings | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/tests/steward/test_announcements.py | T2 | acceptance check 7 has passing tests; suite passes | S |
| T6 | Cover the flow end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_announcements.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T3; T4; T5 | acceptance checks 6, 8 and 9; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | M |

## Graph

- Wave 1: T1. Its open PR 94 from version 1 continues as T1 here, with a new round for the ack change.
- Wave 2: T2 (command and its text).
- Wave 3, in parallel: T3 (freeze, a coder), T4 (role text, S size) and T5 (steward, S size). T4 and T5 go to the lead's subagents, each on its own branch and PR. The three touch different files.
- Wave 4: T6, the integration step. Its review covers S1 as a whole.

Each task is reviewed on its own PR before its merge; T6's review is the review of the whole.

## Envelope

At most 2 coders and the reviewer at once. Threads in total: 4 coders (T1, T2, T3, T6) and 1 reviewer; T4 and T5 run as the lead's subagents. Inside the factory's envelope (4 at once, 12 a day, largest plan L, 2 rounds, 8 hours).

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 3 | 5 | 2 | 8h |
