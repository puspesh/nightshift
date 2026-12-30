---
plan: core-follow-ups
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Core follow-ups from stage 2 reviews

## Goal and why

Serves G1 ("plus fixes for problems found while using nightshift"). The reviews of S1, S4 and the fixes plan left small gaps that no running plan owns. The first matters most for the standing rule that solutions stay generic: the card plan approval gate (S4 D2) runs only because the files task store adapter calls it, so a second task store adapter could skip it.

## Scope

1. The card plan approval gate runs in the core's generic `tasks from-plan` path, before any task store adapter is called, with a contract test that holds for every task store adapter.
2. The route word `coordinator` is refused for every role kind that runs in a thread of its own (lead, worker, reviewer, validator, steward), whose messages it would misroute; it stays allowed only for the orchestrator and a role with no kind yet.
3. `announce due` and `announce list` skip an agents.json entry with a bad thread value and report it, instead of failing for the whole audience.
4. Records the code already writes but the schemas don't describe: the steward report's `since`, `to_confirm` and `confirmed` (approval ids only); a setup step's optional machine check (`check: {kind, value}`, as setup_todos.py reads it), so adapters and types can declare one.
5. `ledger list` shows an announcement event's `action` and announcement id.
6. docs/genericity-check.md lists the one kept credit link in checkpoint.md.
7. Every agent commit carries the trailers, merge commits included (D1): nightshift-core/CLAUDE.md and the development type's coder role say so.
8. `ns.py plan graph` generates a plan's Graph section from its task table (D2).

## Out of scope

Taken to the owner by the orchestrator, not built here: the root .gitignore ignores CLAUDE.md, docs/plans/ and every plans/ folder (outside this factory's scope); whether building subagents count toward the agent limit. Until answered, subagents count and `git add -f` is used.

## Design

All paths are in `nightshift-core/`.

- **Gate.** ns.py's dispatch for `tasks from-plan` calls `nslib.plans.card_plan_gate` before handing the command to the adapter (the `ON_TOP` path). The files adapter's own call is removed, so the core's call is the one guard and the contract test checks it. A test runs `tasks from-plan` on a card plan with a fake second task store adapter that has no gate of its own and sees the refusal.
- **Route word.** `agents set --thread coordinator` exits 3 when the role's kind is lead, worker, reviewer, validator or steward, naming the rule, which actions.md ("Answers") states once. The orchestrator has no thread of its own and a role with no kind has no thread yet; the steward is a standing thread, so it is refused like the rest. Existing rows are left as they are.
- **Bad thread value.** announce.py reports `bad_thread: <role>` in its output and skips that entry; the rest of the audience is handled.
- **Schemas.** `schemas/records/steward-report.json` and its template gain `since`, `to_confirm` and `confirmed` (`confirmed` items are approval event ids). `schemas/config/common.schema.json` `setup_step` gains an optional `check` with `kind` (`path_exists` or `config_set`) and `value`.
- **ledger list.** For kind `announcement` it prints `action` and `announcement` next to the id.
- **Trailers on merges (D1).** A merge of the base into a task branch is an agent commit, so it carries `Nightshift-Run` and `Nightshift-Role` like any other (`git merge -m` with both lines). The steward's `commits` check already reads trailers; nothing else changes.
- **plan graph (D2).** `ns.py plan graph --plan PATH` reads the task table with the same parser as `tasks from-plan`, groups tasks into waves by `depends` and by shared `touches` (two tasks that touch one file never share a wave), and prints the Graph section's wave lines, who runs each task (size S to a subagent, larger to a coder, per the spec's graph rules) and, after parallel code waves, the integration line; nothing in the Graph is added by hand; `--write` replaces the section in a draft (never in a frozen or merged plan). It no longer exits 9.

### Order with other running work

Every build task here also changes docs/cli.md (type principle D2: docs in the same PR), so they run one at a time on it. Shared files: docs/cli.md (S3 T1, running), ns.py (S2 T4, S3 T3, S5 T2, S7 T2, S9 T2), status.py (S2 T4, S6 T2), steward.py (S7 T4), docs/formats.md (S3 T1, running). Each task here on one of those files starts after the other plans' running tasks on that file are merged; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. No outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `tasks from-plan` refuses a card plan that needs approval and has none, through a fake task store adapter with no gate of its own; the files adapter no longer calls the gate itself and still passes its tests; cli.md's `tasks from-plan` entry and adapter section say the gate runs before the adapter. Tested.
2. `agents set --thread coordinator` exits 3 for a lead, worker, reviewer, validator or steward role and is accepted for the orchestrator and a role with no kind; cli.md's `agents set` entry and actions.md state the rule. Tested.
3. With one agents.json entry carrying a bad thread value, `announce due` and `announce list` still answer for the rest and report the bad entry; cli.md describes `bad_thread`. Tested.
4. A steward report with `since`, `to_confirm` and `confirmed` validates, and one whose `confirmed` holds a non-approval id doesn't; a setup step with a `check` validates and the setup to-dos read it; docs/formats.md describes the three steward report fields and the setup step `check`. Tested.
5. `ledger list` shows action and announcement for announcement events, and cli.md's `ledger list` entry says so. Tested.
6. nightshift-core/CLAUDE.md and the coder role say merge commits carry both trailers. docs/genericity-check.md lists the credit link; the genericity check, `secrets scan` and the whole suite pass (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); one CHANGELOG entry under Unreleased.
7. `plan graph` prints waves where every task comes after its depends and no two tasks in one wave share a touched file, with who runs each task and the integration line; `--write` refuses a frozen `v<N>/` file; cli.md describes it. Tested.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 and D2 are minor and settled.
