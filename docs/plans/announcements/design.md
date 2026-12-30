---
plan: announcements
version: 2
factory: nightshift-dev
area: core
lead: dev-lead
---

# S1 Announcements: send, acks, freeze

## Changes from version 1

Version 1 is frozen at merge commit e4005436e5a5be0fec318a47867b3af2c85fbf28. The reviewer's drift check (30 Dec) found two drifts from the spec and five smaller points; this version goes back to the spec on each:

- Acks are one file per thread, `acks/<thread>.md`, as the spec says (v1's role-and-lead-number names collide: coders share a role and have no lead number). Decision D5 supersedes D1.
- A freeze holds exactly the effect types it names, with no exemption logic. So an incident rollback is held only when a freeze names its type: the spec's "never blocks an incident rollback unless it says so by name". Nothing is read from the caller's key fields. D6 supersedes D3.
- The refusal is reported as `frozen` (the spec's "blocked: frozen"), not `held`.
- Exit codes follow docs/cli.md's table: 2 for a malformed argument, 4 for an unknown factory, role or id, 1 for a failed check.
- Any parent agent, not only the lead, puts the active announcements into its subagents' briefs.
- Docs change in the PR that makes them stale (type principle D2): the command task also enables the text in actions.md and orchestrator.md, the freeze task updates docs/cli.md. The CHANGELOG entry is written once, by the integration task (D7).
- A freeze for a role audience holds the effects that role starts.

## Goal and why

Serves G1 (stage 2 items S1 to S17 merged). S1 is first in wave 2A and depends only on the core. Today `announce` exits 9: actions.md says anyone may ask for an announcement but the orchestrator can only answer "not enabled". Later items need it: a tool that goes down is announced to the factories that use it, and a rollback's after-step announces a freeze (S13 to S15).

## Scope

- The announcement and ack records: format, schemas, templates.
- One ledger kind, `announcement`, for send, resend and end.
- The `announce` command in ns.py: send, list, ack, due, end.
- Freezes: an announcement may hold effect types for a while. The effect pre-check refuses a held effect, and the waiting list marks approvals that a freeze holds.
- Role text: every agent reads and acks the announcements for it at the start of each run; the orchestrator sends, resends and flags; a lead puts active announcements into briefs, subagents included.
- The steward's daily checks gain three announcement findings.

## Out of scope

- The control page's read counts and the freeze line under the status line (S6). This plan only makes the files those read.
- Ending a factory's announcements when the factory ends belongs with S3, which adds ending factories. S3's row in the stage-2 list doesn't say so yet, so the lead asks the orchestrator to add it there.
- Turning an often-renewed announcement into a proposed doc edit (S10, S11). Here the steward only reports it.
- Incidents and rollbacks (S14, S15). A freeze already holds only what it names, so they need nothing new here.
- A new skill version. The release that carries S1 is packaged and switched on separately, with the owner's approval.

## Design

All paths are in `nightshift-core/`. The spec's rules ("Announcements" under Standard actions, and the appendix's record formats) are kept as they are. This plan only says how they are stored and checked.

### Records

`announcements/<id>/announcement.md` (writer: the orchestrator, written once):

| Field | Meaning |
|---|---|
| `id` | from `nslib.ids`, like every record |
| `audience` | `all`, `factory:<name>` or `role:<role>` |
| `text`, `why` | one short paragraph each |
| `urgency` | `urgent` or `normal` |
| `sent_at`, `expires_at` | `expires_at` at most 30 days after `sent_at` |
| `request` | the request id that asked for it, or none when the orchestrator sends one on its own (a tool down, a registry `after` step) |
| `holds` | optional: effect types that may not start while it is in force (a freeze), each named exactly, no patterns |
| `renews` | optional: the id of the announcement this one continues |

`announcements/<id>/acks/<thread>.md` (writer: that agent's thread): `thread`, `role`, `read_at`, all required. The file name is the thread id from `status/agents.json`; the one role with no thread id there (the orchestrator, reached by its own route) uses its role name instead. A second ack by the same thread changes nothing, and two coders never share a file (decisions D5).

Ledger: one new kind, `announcement`, with `action` `sent`, `resent` or `ended` and the announcement id. Ending early (`ended`) cites its source, for example the owner's message or the effect that lifts a freeze.

An announcement is **active** when it was sent, `expires_at` is in the future and no `ended` event exists for it. It is **for** an agent when its audience is `all`, the agent's factory or the agent's role (from `status/agents.json`).

### Command: `ns.py announce`

| Subcommand | Who | Does |
|---|---|---|
| `send --audience A --text T --why W --urgency U --expires ISO [--holds TYPE ...] [--request ID] [--renews ID]` | orchestrator only (exit 3 for any other role) | checks, writes the record and the `sent` event; prints the live threads in the audience from agents.json, for the orchestrator to message at once when urgent |
| `list [--for ROLE] [--all]` | anyone | the active announcements for that role (default: the caller), with each one's ack count; `--all` adds expired and ended |
| `ack ID` | any agent | writes the caller's ack file, named by its thread; a second ack changes nothing |
| `due` | orchestrator | urgent active announcements whose live audience threads haven't acked: those 15 minutes after `sent` are to resend (the orchestrator messages them and runs `announce resent ID`), those 15 minutes after `resent` are flags |
| `resent ID` / `end ID --source S` | orchestrator | write the `resent` or `ended` event |

`send` refuses an unknown factory or role (exit 4), a malformed argument (exit 2), and an expiry past 30 days or in the past or a `holds` type the registry doesn't know (exit 1). These follow docs/cli.md's exit-code table. `renews` counts the chain; a third renewal is allowed but reported (the steward finding below).

Rules from actions.md that a script can't check stay rules: an announcement may only inform or tighten, never loosen, change a goal or last for good. `holds` is the only thing a script acts on, and it can only add a refusal.

### Freezes

- `effect intent` (nslib/effects.py) refuses with exit 3, error code `frozen`, when an active announcement whose audience covers the intent holds its effect type. Audience `all` covers every intent, `factory:<name>` the intents of that factory, `role:<role>` the intents that role writes. The error names the announcement and its expiry. Nothing is recorded, so the intent can be tried again after the freeze.
- A freeze holds only the types it names (D6). An incident rollback, like any other effect, is held only when a freeze names its type, which is the spec's rule. The check uses the effect type and the intent's factory and role only; extra `--key` fields play no part, so no caller can step around a freeze by adding one (tested).
- `status rebuild` sets `held_by_freeze: true` on a waiting approval whose effect type is held for it (the field is already in schemas/records/waiting.json).
- The report the lead sends for such a task says "blocked: frozen", with the announcement id.

### Who reads, when

- **Every agent**, first step of every run: `announce list`, then `announce ack` for each one it hasn't acked. One step in each generic role's start routine; it isn't repeated in type role files.
- **Orchestrator**, wake routine step 4 (today "Skip"): run `announce due`; resend or flag. Sending is in actions.md, "announce".
- **Lead**: a brief's `announcements` field (already in schemas/records/brief.json) lists the active ids for that agent.
- **Any parent of a subagent** (lead, worker or reviewer): it puts the active announcements that matter into the subagent's prompt; if an urgent one arrives mid-run, it applies it when the subagent returns and drops any result it makes wrong (spec text, written once in actions.md, "announce").
- **Steward**, daily run, three findings: an urgent announcement still unacked after its resend; a chain renewed more than twice; an announcement whose factory no longer exists in nightshift.yaml.

## Effects

Each task's code PR is `merge_code_pr`, listed as approval in this hands-on factory. The plan itself is approved by merging its PR. Using announcements later sends messages to agent threads inside the project only; no outside effect.

## Acceptance checks

Frozen for version 1 (P7). The task checks in work-plan.md come from these.

1. `announce send` writes a record that validates against `schemas/records/announcement.json` and a `sent` ledger event; it refuses each case listed under "Command" with the exit code given there, and any role but the orchestrator with exit 3. Tests show each.
2. `announce list --for ROLE` returns exactly the active announcements whose audience is `all`, the role's factory or the role, and none that are expired or ended. Tested with at least one of each.
3. `announce ack` writes one ack file per thread, named by the thread id from status/agents.json (the role name for the role with no thread id); two agents of the same role write two files; a second ack by the same thread changes nothing.
4. `announce due` lists an urgent announcement to resend 15 minutes after `sent` while a live thread in its audience hasn't acked, and as a flag 15 minutes after `resent`; acked or normal ones never appear. Tested with a fixed clock.
5. With an active freeze holding `merge_code_pr` for factory F, `effect intent merge_code_pr --factory F` exits 3 with error `frozen`, also when the caller adds extra `--key` fields such as `incident=x`; it passes after `announce end` and after expiry; an effect type the freeze doesn't name passes; a `role:` audience holds only that role's intents. `status rebuild` marks the waiting approval `held_by_freeze`.
6. actions.md, orchestrator.md, lead.md, worker.md, reviewer.md and steward.md say who reads, acks, sends, resends and flags, each rule written once (others cite it), and nothing says announcements are "not enabled". Each PR updates the docs it makes stale (type principle D2); after the last merge docs/cli.md, docs/formats.md and CHANGELOG.md match the code.
7. The steward reports the three findings in "Who reads, when", each tested.
8. Generic: no vendor, tool or factory name in the new code, schemas or rules; audiences and holds name only roles, factories and effect types. `secrets scan` and the genericity check in docs/genericity-check.md pass.
9. The end-to-end test sends an urgent freeze, sees it in a lead's list, acks it, sees an intent held, ends it and sees the intent pass. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Undo is a revert PR into the base branch. The project runs on the released 0.1.0 skill, which ignores `announcements/` and never meets the new ledger kind, so nothing in the running project changes until a new version is approved and switched on.

- A freeze that holds the wrong type could block real work until it expires. Mitigation: `send` refuses unknown types, `end` lifts it at once, and expiry is at most 30 days.
- Agents may skip the read step. Mitigation: the ack counts and the steward finding make a missing read visible.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

In this plan, a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

## Open decisions

None open. D2, D4, D5, D6 and D7 in decisions.md are minor and settled; D1 and D3 are superseded.
