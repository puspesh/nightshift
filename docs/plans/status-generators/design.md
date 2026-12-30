---
plan: status-generators
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S2 Status generators: flow.json, releases.json, stage times

## Goal and why

Serves G1. S2 is in wave 2A and depends only on the core. S5 (daily report and weekly review) and S6 (control page) read only status files, and need these two: `status/flow.json` for the work stages, the stuck-work line and the bottleneck, and `status/releases.json` for the releases with their P-numbers. Today `flow` and `releases` exit 9.

## Scope

- `status/flow.json`: per stage, for all factories and for each, the counts, waits, limits, median times and the bottleneck, as the spec's "The stages" says.
- `status/releases.json`: one entry per release, built from the ledger's effect events, with a P-number given once.
- P-numbers switched on in `ns.py number`.
- `status rebuild` writes both, only when their content changed; the orchestrator's wake routine says so.

## Out of scope

- Reading the files: the daily report (S5) and the control page (S6).
- Host readings and host limits that need a host adapter (S15). A release through a host shows the host's declared limits when an adapter declares them; with no host adapter in the core, the field is empty.
- Lead `status.json` `readings` and per-agent rows: written by leads, not generated here.

## Design

All paths are in `nightshift-core/`. The spec's text is kept; this plan says how it is computed. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### Stages and their sources

Eight stages, keys as in docs/config.md `stage_wait_limits`: `in`, `triage`, `queue`, `plan`, `build`, `review`, `waiting_on_owner`, `live`. Each is read from the record its owner already writes; nothing new is logged.

| Stage | Counted | Read from |
|---|---|---|
| in | intake items received in the last 24 hours (a rate) | intake `received_at` |
| triage | time from received to triaged | intake `triaged_at` |
| queue | intake items not yet taken, plus tasks in `ready` or `waiting` | the lead's status.json: `taken`, and its `tasks` rows |
| plan | plans in draft or waiting to start, one per plan | status.json `plans` |
| build | tasks in `build` | status.json `tasks` rows: stage and `stage_since` |
| review | tasks in `review` | the same |
| waiting_on_owner | open items, one per request, doc edits left out | status/waiting.json `since` |
| live | effects waiting for a check, and those verified in the last 24 hours | ledger effect events |

Every task stage is read from the lead's status.json, never from a task store directly, so the orchestrator needs no factory's store and the numbers match what the lead reported (spec: each stage is read from the record its owner writes).

Blocked is a flag, not a stage: a blocked task counts in the stage where it stopped, and in that stage's blocked count.

Per stage, for all factories and for each: `count`, `oldest_wait`, `blocked`, `oldest_blocked_wait`, `limit`, `median` and `finished_24h`, plus `state` (`green` under 60% of the limit, `amber` under 100%, `red` over it or when anything is blocked). `bottleneck` names the stage: a blocked stage first (the oldest blocked wait wins), else the stage furthest over its limit; `waiting_on_owner` counts like any stage; none when nothing is over.

Limits come from the effective rules (`stage_wait_limits`: nightshift.yaml defaults, a factory's own values on top), read with the same code as `config effective`. `live` has no wait limit (it isn't a `stage_wait_limits` key): its `limit` is null, its `state` is green unless a check failed or is blocked, and it is never the bottleneck by wait.

**Stage times.** `median` is the median time an item spent in the stage, over the items that left it in the last 7 days. Task stage changes come from run records' `timeline` (every stage change with its time, already in the run record format), never from one task store's own history, so it works the same with any adapter (D1). Intake and waiting times come from their records' own times.

### Releases

`status/releases.json` lists, newest first, the releases of the last 48 hours (the spec's window): each effect with a `done` (or `done-by-owner`) event in that window whose effect type has a `release_kind` other than `none` and whose done evidence shows it was a release (docs/config.md: a merge is a deploy release only when its evidence holds a deploy). Each entry:

- `number` (P-n), `effect` (intent id), `title` (the registry entry's `summary` with the key fields), `short` (about 28 characters: the effect type and its key's main field, such as `merge pr 42`), `kind` (the release kind), `factory`;
- `done_at`, and the approval event (or the auto policy hash) the intent cited;
- `check`: `waiting` with `next_check_at`, `verified`, `failed` or `unverifiable`, from the latest check event;
- `undo`: the registry entry's `undo.text`;
- `limits`: for a release that went through a host (its registry entry's `through.role` is `host`), the host adapter's declared capabilities, such as its rollback depth; otherwise none;
- `incident`: the key's incident field, when the registry key lists one.

P-numbers are given like R-numbers (nslib/numbers.py, `number give P`): once per release, never reused, rebuilt from the ledger. A `P` number is recorded with its own ledger event so a rebuild finds it (D2).

### Wiring

- `ns.py flow` and `ns.py releases` (today exit 9) each write their file and print its content; `status rebuild` runs both after the other status files and rewrites a file only when its content changed (as for the others). roles/orchestrator.md step 7 names the two files.
- `flow` only reads records. `releases` also gives P-numbers, which writes a ledger event (D2), so only the orchestrator runs it, as it runs `status rebuild`; the number writer is the orchestrator, as for R-numbers.

### Order with other running work

S1 (announcements) and the switch-on fixes run at the same time and touch some of the same files. Tasks here that touch a shared file start only after the other plan's task on that file is merged, and branch from the base branch after it:

- T1 (`schemas/records/ledger-event.json`, `docs/formats.md`, `docs/cli.md`) after announcements/v2/T1 and T3, and switch-on-fixes/v1/T2 and T4 (all touch docs/cli.md).
- T4 (`ns.py`, `nslib/status.py`, `docs/cli.md`, `roles/orchestrator.md`) after announcements/v2/T2 and T3, and switch-on-fixes/v1/T1, T2 and T4.
- T5 (`CHANGELOG.md`) after announcements/v2/T6 and switch-on-fixes/v1/T6, which also write it.
- Any other plan merged before a task here starts is handled the same way: the task waits for the other plan's task on the same file and branches after its merge.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory (merged under the owner's standing rule after a "no drift" review). The plan is approved by merging its PR. The new commands only read records and write status files: no outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `ns.py flow` writes status/flow.json that validates against `schemas/records/flow.json`, with the eight stages for all factories and for each, and each field listed under "Stages and their sources". Tested with fixture records and a fixed clock.
2. Each stage is counted from the record the table names, and a blocked task counts in its stage's blocked count, never as a stage. One test per stage.
3. `state` and `bottleneck` follow the rules above: blocked first, then furthest over its limit, `waiting_on_owner` included. Limits come from the effective rules, a factory's own value winning over the default. Tested.
4. `median` uses run record timelines over the last 7 days and is the same whichever task store adapter is configured (tested with the task files adapter and a fake adapter).
5. `ns.py releases` writes status/releases.json that validates against `schemas/records/releases.json`: only done effects of the last 48 hours whose kind and evidence make them a release; each entry has the fields listed under "Releases", `limits` only for releases through a host; its check state follows the latest check event; only the orchestrator may run it. Tested, including a merge with no deploy (no entry) and a release older than 48 hours (no entry).
6. P-numbers: `number give P` works; a release keeps its number across rebuilds and numbers are never reused. Tested.
7. `status rebuild` writes both files only when their content changed; roles/orchestrator.md and docs/cli.md describe them; `flow` and `releases` no longer exit 9.
8. Generic: no vendor, tool or factory name in the new code, schemas or rules (the genericity check in docs/genericity-check.md, and `secrets scan`, pass).
9. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); the end-to-end test runs a merge with a check and sees it in both files.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The files are derived: deleting them loses nothing, and the next rebuild writes them again. The project runs on 0.1.0 until a new version is approved, so nothing running changes.

- Wrong numbers mislead the report and page. Mitigation: every value comes from one record, named in the table, and is tested per stage.
- P-numbers given twice would confuse typed replies. Mitigation: the same scan-and-give code as R-numbers, with a test.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 and D2 are minor and settled.
