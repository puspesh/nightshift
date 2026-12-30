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

1. The orchestrator records the published page's artifact id by editing `status/page.json` by hand (roles/orchestrator.md "Record"). Every other status write goes through `ns.py`, which checks the writer and the value. A hand edit can break the file's schema, and nothing records who wrote it.
2. A transitory agent (a worker, reviewer or validator thread) has no health limit, because status/agents.json doesn't hold its brief's deadline (page.py: "which agents.json doesn't hold yet"). A coder thread that stops past its deadline is never a health problem on the page.

## Scope

- `ns.py status publish --artifact ID`: the orchestrator records the page's artifact id.
- `agents set --deadline ISO`: the brief's deadline stored for a transitory agent; page.json's health inputs carry it; the page counts an agent past its deadline, not ended, as a health problem.
- The CHANGELOG entry.

## Out of scope

- Publishing the page itself (an artifact call the orchestrator makes; S6 orchestrator.md already says when).
- Other follow-ups in the lead's list that touch files held by PRs waiting for the owner (ledger.py, from_plan.py, apply.py): a later plan.

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### status publish

`ns.py status publish --artifact ID` (the orchestrator only; exit 3 for any other role): sets `published.artifact` in status/page.json, keeping every other field, and validates the file against schemas/records/page.json before writing (exit 2 on an id the schema refuses). It writes nothing else. `status rebuild` already keeps the field. Writing the same id again is a no-op with the same result. A different id while one is set exits 3 unless `--replace` is given: orchestrator.md says to republish the same artifact, never a second one, so replacing is a deliberate step (D1). Result: `artifact`, `path`. roles/orchestrator.md's "Record" line says to run the command instead of editing the file.

### Transitory agents' deadline

- schemas/records/agents.json: each agent gains an optional `deadline` (timestamp). It is required for a worker, reviewer or validator started for one task (`standing: false`), and not allowed for lead, steward and orchestrator kinds, whose limit is fixed.
- `agents set ... --deadline ISO`: the orchestrator passes the brief's `deadline`. A transitory kind without `--deadline` exits 2; a lead, steward or orchestrator with one exits 2. `agents set` on an existing entry keeps its deadline unless a new one is given.
- page.py's health inputs: each agent entry gains `deadline` (null for long-running kinds); `limit` stays as today.
- control-page/state.js: an agent that is not ended and whose `deadline` has passed is a health problem ("agent past its deadline"), counted in the same one list as the other health problems (S6 "one health-problem list"). An agent with a `last_seen` past its `limit` stays as today.
- docs/cli.md (`agents set`), docs/formats.md (agents.json and the health inputs) and roles/orchestrator.md ("Start and record") say so, each once (type principle D2).

### Order with other running work

docs/cli.md is also changed by PRs 128 and 145, held for the owner, and nslib/status.py by PR 145: whichever merges second merges the base in first, with trailers. T1 and T2 share page.py, cli.md and orchestrator.md, so they run in order.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. The new commands write only project files (status/): no outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `status publish` sets `published.artifact` and nothing else, refuses any role but the orchestrator, refuses a second, different id without `--replace`, and a later `status rebuild` keeps the id. Tested.
2. `agents set` requires `--deadline` for a transitory agent and refuses it for long-running kinds; the deadline is kept on a later `agents set` without it; page.json's health inputs carry it; the page counts an agent past its deadline and not ended as one health problem, and an ended one or one before its deadline as none. Tested, including the page state test.
3. roles/orchestrator.md, docs/cli.md and docs/formats.md describe both, each once (type principle D2).
4. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The project runs on 0.1.0 until a new version is approved.

- An agents.json written before T2 has transitory agents with no deadline. Mitigation: the schema change applies to new writes; `status rebuild` reads an old entry without a deadline as no limit, as today, and lists it in `notes`.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 is minor and settled.
