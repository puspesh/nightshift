---
plan: core-follow-ups-3
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Core follow-ups 3: page publishing and transitory agents' deadlines

## Goal and why

Serves G1. Two gaps that S6 (control page) reviews found, both in files no running task holds for long:

1. The orchestrator records the published page's artifact id by editing `status/page.json` by hand (roles/orchestrator.md "Record"). Every other status write goes through `ns.py`, which checks the writer and the value. A hand edit can break the file's schema, and it leaves no trace of when the id was set or which id it replaced.
2. A transitory agent (a worker, reviewer or validator thread) has no health limit, because status/agents.json doesn't hold its brief's deadline (page.py: "which agents.json doesn't hold yet"). schemas/records/page.json already defines that limit ("the time left on its brief's deadline when it started, null when unknown"), but page.py always writes null, so a silent coder thread is never a health problem.

## Scope

- `ns.py status publish --artifact ID`: the orchestrator records the page's artifact id.
- `agents set --deadline ISO`: the brief's deadline stored for a transitory agent, and page.json's existing `limit` filled from it. No new kind of health problem.
- The CHANGELOG entry.

## Out of scope

- Publishing the page itself (an artifact call the orchestrator makes; S6 orchestrator.md already says when).
- Other follow-ups in the lead's list that touch files held by PRs waiting for the owner (ledger.py, from_plan.py, apply.py): a later plan.

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### status publish

`ns.py status publish --artifact ID [--replace]` (the orchestrator only; exit 3 for any other role) sets `published.artifact` in status/page.json, keeping every other field. It validates the file against schemas/records/page.json before writing (exit 2 on an id the schema refuses). `published` gains two fields: `recorded_at` (when the command wrote the id) and `replaced` (the id it replaced, or null), so the file itself shows when the id was set and what it replaced (D2). `status rebuild` keeps all three. Writing the same id again is a no-op with the same result. A different id while one is set exits 3 unless `--replace` is given. orchestrator.md says to republish the same artifact and never a second one, so replacing is a deliberate step (D1). Result: `artifact`, `replaced`, `path`. roles/orchestrator.md's "Record" line says to run the command instead of editing the file, and docs/formats.md describes the two fields.

### Transitory agents' deadline

- schemas/records/agents.json: each agent gains an optional `deadline` (timestamp). It isn't allowed for lead, steward and orchestrator kinds, whose limit is fixed.
- `agents set ... [--deadline ISO]`: the orchestrator passes the brief's `deadline` for a worker, reviewer or validator. The flag is optional, so existing calls and records keep working. A lead, steward or orchestrator with one exits 2. `agents set` on an existing entry keeps its deadline unless a new one is given.
- page.py's health inputs: a transitory agent's existing `limit` is the seconds from its `started_at` to its `deadline`, as schemas/records/page.json already defines it ("the time left on its brief's deadline when it started"). It is null, as today, when either is missing. Long-running kinds keep STANDING_LIMIT. The page's existing rule (silent past its limit) then applies, with no change to the page, its schema or the health problem list.
- `status rebuild` names, in its returned `notes` (page.json has no notes field), each running transitory agent with no deadline, so a missing one is seen rather than silently unlimited.
- The control page's generated sample days (tests/control_page/make_samples.py) don't change: their agents already carry `limit` values.
- docs/cli.md (`agents set`), docs/formats.md (agents.json) and roles/orchestrator.md ("Start and record") say so, each once (type principle D2).

### Order with other running work

docs/cli.md is also changed by PRs 128 and 145, held for the owner, and nslib/status.py by PR 145: whichever merges second merges the base in first, with trailers. T1 and T2 share page.py, cli.md and orchestrator.md, so they run in order.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. The new commands write only project files (status/): no outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `status publish` sets `published.artifact`, `recorded_at` and `replaced` and nothing else, refuses any role but the orchestrator, refuses a second, different id without `--replace`, records the replaced id with it, and a later `status rebuild` keeps all three. Tested.
2. `agents set` stores `--deadline` for a transitory agent and refuses it for long-running kinds; the deadline is kept on a later `agents set` without it; page.json's `limit` for that agent is the seconds from `started_at` to `deadline`, and null without a deadline, which `status rebuild` names in its returned `notes`; existing calls without the flag still work. Tested.
3. roles/orchestrator.md, docs/cli.md and docs/formats.md describe both, each once (type principle D2).
4. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The project runs on 0.1.0 until a new version is approved.

- An agents.json written before T2 has transitory agents with no deadline. Mitigation: the field is optional; such an entry keeps a null limit, as today, and `status rebuild` names it in `notes`.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 and D2 are minor and settled.
