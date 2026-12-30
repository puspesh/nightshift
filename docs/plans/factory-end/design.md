---
plan: factory-end
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S3 Temporary factories, /factory end and remove, the shutdown checklist

## Goal and why

Serves G1. S3 is in wave 2A and depends only on the core (plus S1 for one step, below). Today `/factory <name> end` and `/factory remove` answer "This comes with stage 2", so a factory can't be ended and a temporary one (a two-week launch) has nowhere to go when its condition is met. The settings already allow `lifetime: temporary` and `ends_when`.

## Scope

- `/factory <name> end`: one shutdown checklist, run through the change path like a pause.
- `/factory remove`: reverses init by ending every factory, switching off the project's schedules, and listing the to-dos to undo outside.
- Temporary factories: checking `ends_when`, and who reports it.
- Ending a factory's announcements when it ends (added to S3's row on 30 Dec).

## Out of scope

- Withdrawing pending doc edits for the factory's docs: S10 adds doc edits and adds that step to this checklist.
- Relay route rows: the relay comes with S13. The checklist's step for rows outside nightshift is generic ("a to-do for each outside row a service of the factory declares"), so S13 only declares its rows.
- Deleting anything: an ended factory is archived, never deleted.

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### End is a change, like pause

`/factory <name> end` proposes a change whose record holds an `end` block (D1), built at propose time and shown on the card, so the owner approves exactly what will be done:

| End block field | Holds |
|---|---|
| `factory` | the factory |
| `condition_met` | the `ends_when` check result, when the factory is temporary |
| `tasks` | open tasks, each with the factory that receives it (from `provides` links) or `close` |
| `requests` | open requests and cards to withdraw |
| `effects` | effects still waiting for a check, each handed to the receiving factory's lead or to the orchestrator |
| `schedules`, `tools` | its schedules to switch off and its tool grants to remove |
| `outside` | to-dos for the owner: rows outside nightshift a service of the factory declares, and its open branches and draft PRs (from the code host's `list` of PRs where the adapter has it, else a to-do to look) |
| `docs` | its context docs and checkpoint files: handed to a named owner or archived |
| `announcements` | its active announcements to end |
| `agents` | its agents to end |

**Class.** An end needs the owner's approval on a card, unless the approved definition's `ends_when` is met: then the lead reports it, the orchestrator checks it with `factory end-check`, and the end applies as a tightening (it only switches things off). classify.py's fixed list gains that one case.

**Validator.** It refuses an end while another factory has tasks that depend on this factory's `provides` names and no hand-over is listed for them.

**Apply steps** (each safe to repeat, recorded with `--did` like the others): hand open tasks to the receiving factory's intake; withdraw open requests (`withdrawn` ledger events citing the change); hand over effects pending a check; end its announcements (`announce end`, once S1 is merged; before that the step is skipped and says so); schedules off; remove tool grants; raise the `outside` to-dos; hand over or archive docs and checkpoints; end its agents (`agents end`); write a final report into the factory's last run record; move `factories/<name>/` to `archive/<name>-<date>/` (the one allowed move of run records); rebuild status files. AUDIT.md and the status generators read `archive/` too.

### Temporary factories

- `ns.py factory end-check NAME` reads `ends_when` (a date, a goal met, or all tasks done) and says met or not met, with the evidence (the date, the goal reading, the open task count).
- The lead runs it at the start of each run in a temporary factory and, when met, reports done to the orchestrator citing the result (roles/lead.md, one line).
- The steward's daily run flags a temporary factory whose condition has been met for more than a day with no end change proposed.

### /factory remove

A project-level change that lists, on one card: an end block per factory (as above), the steward's schedules, and the outside to-dos that init raised (from `setup todos`, reversed: a sign-in to revoke, a setting to undo). Apply ends each factory, switches off every schedule, ends the steward, and moves nothing else: `nightshift/` stays, with the ledger, as the record. A later `/factory init` starts over.

### Order with other running work

The files here (apply.py, classify.py, validate.py, steward.py, commands/factory.md, roles/orchestrator.md, roles/lead.md, docs/cli.md, docs/formats.md, schemas/records/change.json) are shared with S1, S2 and the fixes plan. This plan's tasks start only after those plans' tasks on the same files are merged, and branch from the base branch after them: T1 after S1's T1 and S2's T1; T2 and T3 after the fixes plan's T1; T4 after S1's T4 and T5 and the fixes plan's T3. The announcement step needs S1's T2 merged.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. Ending a factory in a project is itself a change the owner approves (above).

## Acceptance checks

Frozen for version 1 (P7).

1. `/factory <name> end` proposes a change whose record has the end block with every field above, validated by `schemas/records/change.json`, and whose card shows it. Tested with a factory that has open tasks, requests, a pending check, schedules, tools and an announcement.
2. The class is approval, except when `factory end-check` says the definition's `ends_when` is met: then tighten. Tested both ways.
3. The validator refuses an end while another factory's task depends on this factory's `provides` name with no hand-over listed. Tested.
4. Applying an end runs every step in "Apply steps", each safe to repeat (a resume after a stop halfway finishes it), and leaves the factory under `archive/<name>-<date>/` with its run records, no schedule on, no tool grant, its requests withdrawn in the ledger and its agents ended. Tested.
5. `factory end-check` reports met or not met with evidence for each of the three `ends_when` forms. The steward flags a met condition older than a day with no end change. Tested.
6. `/factory remove` proposes one project change covering every factory, the steward's schedules and the reversed setup to-dos; applying it leaves no schedule on and every factory archived. Tested.
7. commands/factory.md no longer says "comes with stage 2" for end and remove, and commands/factory.md, roles/orchestrator.md, roles/lead.md, docs/cli.md and docs/formats.md each describe their part once, in the PR that makes the old text stale (type principle D2).
8. Generic: no vendor, tool or factory name in the new code or rules; `secrets scan` and the genericity check pass.
9. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test ends a temporary factory whose date has passed.

## Risks and rollback

safe to roll back: yes for the code (revert PRs; nothing running uses it until a new version is approved). Ending a factory in a project is undone by restoring its folder from `archive/` and approving a change that switches its schedules and tools back on; the ledger keeps the approved files, so nothing is lost.

- An end that drops work silently. Mitigation: the end block lists every open item and where it goes, on the card, and the validator refuses dangling dependencies.
- A partial end. Mitigation: each step is recorded and safe to repeat; `change resume` finishes it.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 is minor and settled.
