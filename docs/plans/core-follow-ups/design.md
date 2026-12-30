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
2. The route word `coordinator` is accepted only for a role that has no thread of its own; `agents set` refuses it for a lead, worker or reviewer, whose messages it would misroute.
3. `announce due` and `announce list` skip an agents.json entry with a bad thread value and report it, instead of failing for the whole audience.
4. Records the code already writes but the schemas don't describe: the steward report's `since`, `to_confirm` and `confirmed` (approval ids only); a setup step's optional machine check (`check: {kind, value}`, as setup_todos.py reads it), so adapters and types can declare one.
5. `ledger list` shows an announcement event's `action` and announcement id.
6. docs/genericity-check.md lists the one kept credit link in checkpoint.md.

## Out of scope

Asked of the orchestrator, not built here: the root .gitignore ignores CLAUDE.md, docs/plans/ and every plans/ folder (outside this factory's scope, so the owner's); whether building subagents count toward the agent limit (a limits question for the owner); where `plan graph` belongs; whether merges of the base into a task branch need trailers.

## Design

All paths are in `nightshift-core/`.

- **Gate.** ns.py's dispatch for `tasks from-plan` calls `nslib.plans.card_plan_gate` before handing the command to the adapter (the `ON_TOP` path). The files adapter's own call stays harmless (the gate is idempotent) or is removed. A test runs `tasks from-plan` on a card plan with a fake second task store adapter that has no gate of its own and sees the refusal.
- **Route word.** `agents set --thread coordinator` exits 3 when the role's kind is lead, worker or reviewer (from the role records), naming the rule in actions.md. Existing rows are left as they are.
- **Bad thread value.** announce.py reports `bad_thread: <role>` in its output and skips that entry; the rest of the audience is handled.
- **Schemas.** `schemas/records/steward-report.json` and its template gain `since`, `to_confirm` and `confirmed` (`confirmed` items are approval event ids). `schemas/config/common.schema.json` `setup_step` gains an optional `check` with `kind` (`path_exists` or `config_set`) and `value`.
- **ledger list.** For kind `announcement` it prints `action` and `announcement` next to the id.

### Order with other running work

Shared files: ns.py (S2 T4, S3 T3, S5 T2, S7 T2, S9 T2), status.py (S2 T4, S6 T2), steward.py (S7 T4), docs/formats.md (S3 T1, running). Each task here on one of those files starts after the other plans' running tasks on that file are merged; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. No outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `tasks from-plan` refuses a card plan that needs approval and has none, through a fake task store adapter with no gate of its own; the files adapter still passes its tests. Tested.
2. `agents set --thread coordinator` exits 3 for a lead, worker or reviewer role and is accepted for the orchestrator. Tested.
3. With one agents.json entry carrying a bad thread value, `announce due` and `announce list` still answer for the rest and report the bad entry. Tested.
4. A steward report with `since`, `to_confirm` and `confirmed` validates, and one whose `confirmed` holds a non-approval id doesn't; a setup step with a `check` validates and the setup to-dos read it. Tested.
5. `ledger list` shows action and announcement for announcement events. Tested.
6. docs/genericity-check.md lists the credit link; the genericity check, `secrets scan` and the whole suite pass (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); one CHANGELOG entry under Unreleased.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None.
