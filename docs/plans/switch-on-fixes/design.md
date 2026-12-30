---
plan: switch-on-fixes
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Fixes from switching nightshift on

## Goal and why

Serves G1's second half ("the problems found while using it"). Switching 0.1.0 on in a real project showed eight gaps (intake item from the orchestrator, from the steward's first report) and the lead found three more while starting. Each one makes an agent work around the skill instead of following it. Small, and independent of S1, so it can run beside it.

## Scope

Each gap, with where it showed and the fix:

| # | Gap | Fix | Task |
|---|---|---|---|
| 1 | steward.md: an approval given in a message that names no R-number isn't covered | The owner decided (D3): when exactly one approval is open and the owner's meaning is clear, a reply without a number counts; the orchestrator records it for that request's exact hash and says what it recorded; in every other case it asks. replies.md states the rule (T1, replacing "a reply that names no number approves nothing"); steward.md cites it (T7) | T1, T7 |
| 2 | `steward run` drops `confirmed` from its report | Keep `confirmed` in the report, so it shows which approvals were checked at their source | T3 |
| 3 | The platform can't create a scheduled task switched off, and adds a few minutes of drift | Say both are expected: create, then switch off at once; drift of minutes is normal and nothing depends on the exact minute | T1 |
| 4 | checkpoint.md calls `last_event` a ledger event; steward.md puts its report id there | steward.md writes the last ledger event it covered, and the report id goes in `pointers` | T3 |
| 5 | An approval can be a thread's root message, so a later reader may take it for that thread's brief | replies.md: an approval is read by its id and its author only; the brief a thread started from never counts as an answer, and an approval is always cited by id | T1 |
| 6 | `agents set` needs a thread id, but the orchestrator has none; it is reached another way | A role's `thread` may be the route word `coordinator` instead of a thread id, meaning "reach it by the coordinator route"; schedule runs and answers use that route | T2 |
| 7 | The orchestrator can't create scheduled tasks | The change path's `schedules-off` and `schedules-on` steps are done by the role's own thread when the orchestrator can't; the thread reports the task id and the orchestrator records the step. The approval of the change is untouched; only who presses the button changes, and the owner is told (B3 in the drift check) | T1 |
| 8a | SKILL.md and orchestrator.md look for ns.py only under account skills | ns.py is always `scripts/ns.py` next to the SKILL.md that was read; the account path is one example of where that is | T1 |
| 8b | A setup to-do closes only on an owner's message, even when its done check passes by itself | A to-do may carry a check a script can run (a file exists, a config key is set). When `setup todos` sees it pass, it reports so, and the orchestrator withdraws the to-do (a `withdrawn` ledger event, the check output as its reason). Nothing is answered for the owner: every `answer` still cites the owner's card or message | T4 |
| 9 | The repo's own `.gitignore` can ignore the plan home or CLAUDE.md (here both `docs/plans/` and `CLAUDE.md`) | The development lead checks with `git check-ignore` before it writes there, adds such files with `git add -f`, and says so in the PR (decisions D1) | T5 |
| 10 | A host can fix the one branch a thread may push (cloud sessions do) | When the host fixes the branch, the agent uses it, and a lead with one branch keeps one PR of its own open at a time, queueing the next; type principle D1 still holds. Where the owner allows `plan/*` and `task/*` branches, each task gets its own | T5 |
| 11 | A code host may refuse to request a review from the PR's own author (agents commit as the owner) | Not a nightshift gap: nothing in the skill requests a review. Noted here so nobody adds one later; the owner is the assignee instead | none |

## Changes after the drift check

This PR's first head (cf13a308) was checked for drift (reviews/drift-check-2026-12-30.md, part 2). This head follows it: gap 1 no longer loosens the approval rule on the lead's own say; the owner has since decided it (D3), and the plan writes exactly that rule (B1); gap 8b withdraws a to-do rather than answering it (B2); gap 7 is kept and put to the owner (B3); each task has its own branch; docs go in the PR that makes them stale and the CHANGELOG entry is written once, by T6; the generic schema names no host id form.

## Out of scope

- Anything S1 changes (announcements). The two plans touch different files.
- Making the orchestrator able to create schedules or have a thread id: those are the platform's, not ours.

## Design

All paths are in `nightshift-core/`. Each fix is the smallest text or code change that makes the rule match what works. Generic throughout: "coordinator" is the role's route, not a product name; schedules, threads and branches are described by what the host allows, not by a vendor.

- **T1** (skill text): SKILL.md "Running ns.py" (8a); roles/orchestrator.md, matching lines (8a, 6, 7, and the withdraw step of 8b); replies.md (1, 5); commands/factory.md apply steps (3, 7); docs/config.md, the schedule note (3).
- **T2** (role routes): `schemas/records/common.json` `thread` accepts a thread id or the route word `coordinator`; `nslib/status.py` `agents set --thread coordinator`; templates/schedule-run.md uses the coordinator route when the role's thread is `coordinator`; actions.md's answers section says the same in one line.
- **T3** (steward): roles/steward.md (4) and `nslib/steward.py` (2).
- **T7** (steward): roles/steward.md cites replies.md's rule (1).
- **T4** (setup to-dos): each to-do in `nslib/setup_todos.py` gains an optional machine check (`path_exists`, `config_set`); `setup todos` reports `check_passed` with the check output; docs/cli.md says so. The orchestrator's withdraw step is written in orchestrator.md by T1, which waits for T4.
- **T6** (integration): one CHANGELOG entry and the whole suite on the merged base branch.
- **T5** (development type): types/development/roles/dev-lead.md, start routine and "Writing a plan" (9, 10); coder.md gets the branch line (10).

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR.

## Acceptance checks

Frozen for version 1 (P7).

1. Each of gaps 1 to 10 is fixed where the table says, and the text cites the rule once (others refer to it). No approval or answer rule is loosened beyond the owner's decision D3.
2. `steward run` writes `confirmed` into its report; a test shows an approval confirmed at source listed there.
3. `agents set --thread coordinator` is accepted and validates; a schedule-run prompt filled for such a role uses the coordinator route; a test shows both.
4. `setup todos` reports `check_passed` for a to-do whose machine check passes and nothing for an owner-only one; it writes no ledger event; tests show both.
5. No vendor names outside adapters and types/development (genericity check); `secrets scan` passes; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The running project uses the released 0.1.0 until a new version is approved, so nothing running changes.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions. A bare D-number in this plan names a decision in decisions.md.

## Open decisions

D2 was settled by the owner as D3. D1 is minor and settled; the owner may prefer letting the setup PR add exceptions to `.gitignore`, which would add `.gitignore` to the factory's scope (a change through /factory).
