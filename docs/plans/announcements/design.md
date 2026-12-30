---
plan: announcements
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S1 Announcements: send, acks, freeze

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
- Ending a factory's announcements when the factory ends (S3, which adds ending factories).
- Turning an often-renewed announcement into a proposed doc edit (S10, S11). Here the steward only reports it.
- Incidents and rollbacks (S14, S15). The freeze rule for incident effects is defined here, generically, so they need nothing new.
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
| `holds` | optional: effect types that may not start while it is in force (a freeze) |
| `holds_in_incident` | optional: the held types that stay held even for an effect done under an incident |
| `renews` | optional: the id of the announcement this one continues |

`announcements/<id>/acks/<role>-<lead number>.md` (writer: that agent): `role`, `lead_number`, `thread`, `read_at`. One file per agent, so a replaced lead acks again under its new number and nothing is overwritten (decisions D1).

Ledger: one new kind, `announcement`, with `action` `sent`, `resent` or `ended` and the announcement id. Ending early (`ended`) cites its source, for example the owner's message or the effect that lifts a freeze.

An announcement is **active** when it was sent, `expires_at` is in the future and no `ended` event exists for it. It is **for** an agent when its audience is `all`, the agent's factory or the agent's role (from `status/agents.json`).

### Command: `ns.py announce`

| Subcommand | Who | Does |
|---|---|---|
| `send --audience A --text T --why W --urgency U --expires ISO [--holds TYPE ...] [--holds-in-incident TYPE ...] [--request ID] [--renews ID]` | orchestrator only (exit 3 for any other role) | checks, writes the record and the `sent` event; prints the live threads in the audience from agents.json, for the orchestrator to message at once when urgent |
| `list [--for ROLE] [--all]` | anyone | the active announcements for that role (default: the caller), with each one's ack count; `--all` adds expired and ended |
| `ack ID` | any agent | writes the caller's ack file; a second ack changes nothing |
| `due` | orchestrator | urgent active announcements whose live audience threads haven't acked: those 15 minutes after `sent` are to resend (the orchestrator messages them and runs `announce resent ID`), those 15 minutes after `resent` are flags |
| `resent ID` / `end ID --source S` | orchestrator | write the `resent` or `ended` event |

`send` refuses (exit 1): an unknown factory or role, an expiry past 30 days or in the past, a `holds` type the registry doesn't know, and a `holds_in_incident` type not in `holds`. `renews` counts the chain; a third renewal is allowed but reported (the steward finding below).

Rules from actions.md that a script can't check stay rules: an announcement may only inform or tighten, never loosen, change a goal or last for good. `holds` is the only thing a script acts on, and it can only add a refusal.

### Freezes

- `effect intent` (nslib/effects.py) refuses with exit 3, error code `held`, when an active announcement for the intent's factory holds its effect type. The error names the announcement and its expiry. Nothing is recorded, so the intent can be tried again after the freeze.
- Incidents: an effect whose registry key has an `incident` field is done under an incident. A freeze holds it only if its type is in `holds_in_incident` (decisions D3). This is the spec's "a freeze never blocks an incident rollback unless it says so by name", written without naming rollbacks.
- `status rebuild` sets `held_by_freeze: true` on a waiting approval whose effect type is held for its factory (the field is already in schemas/records/waiting.json).

### Who reads, when

- **Every agent**, first step of every run: `announce list`, then `announce ack` for each one it hasn't acked. One step in each generic role's start routine; it isn't repeated in type role files.
- **Orchestrator**, wake routine step 4 (today "Skip"): run `announce due`; resend or flag. Sending is in actions.md, "announce".
- **Lead**: a brief's `announcements` field (already in schemas/records/brief.json) lists the active ids for that agent. For a subagent the lead puts the text in the subagent's prompt; if an urgent one arrives mid-run, the lead applies it when the subagent returns and drops any result it makes wrong (spec text, moved into lead.md).
- **Steward**, daily run, three findings: an urgent announcement still unacked after its resend; a chain renewed more than twice; an announcement whose factory no longer exists in nightshift.yaml.

## Effects

Each task's code PR is `merge_code_pr`, listed as approval in this hands-on factory. The plan itself is approved by merging its PR. Using announcements later sends messages to agent threads inside the project only; no outside effect.

## Acceptance checks

Frozen for version 1 (P7). The task checks in work-plan.md come from these.

1. `announce send` writes a record that validates against `schemas/records/announcement.json` and a `sent` ledger event; it refuses each case listed under "Command" with the stated exit code, and any role but the orchestrator with exit 3. Tests show each.
2. `announce list --for ROLE` returns exactly the active announcements whose audience is `all`, the role's factory or the role, and none that are expired or ended. Tested with at least one of each.
3. `announce ack` writes one ack file per agent, named by role and lead number, and a second ack changes nothing.
4. `announce due` lists an urgent announcement to resend 15 minutes after `sent` while a live thread in its audience hasn't acked, and as a flag 15 minutes after `resent`; acked or normal ones never appear. Tested with a fixed clock.
5. With an active freeze holding `merge_code_pr` for factory F, `effect intent merge_code_pr --factory F` exits 3 with error `held`; it passes after `announce end` and after expiry; an effect with an `incident` key field passes unless its type is in `holds_in_incident`. `status rebuild` marks the waiting approval `held_by_freeze`.
6. actions.md, orchestrator.md, lead.md, worker.md, reviewer.md and steward.md say who reads, acks, sends, resends and flags, each rule written once (others cite it), and nothing says announcements are "not enabled". docs/cli.md, docs/formats.md and CHANGELOG.md match the code.
7. The steward reports the three findings in "Who reads, when", each tested.
8. Generic: no vendor, tool or factory name in the new code, schemas or rules; audiences and holds name only roles, factories and effect types. `secrets scan` and the genericity check in docs/genericity-check.md pass.
9. The end-to-end test sends an urgent freeze, sees it in a lead's list, acks it, sees an intent held, ends it and sees the intent pass. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (D5).

## Risks and rollback

safe to roll back: yes. Undo is a revert PR into the base branch. The project runs on the released 0.1.0 skill, which ignores `announcements/` and never meets the new ledger kind, so nothing in the running project changes until a new version is approved and switched on.

- A freeze that holds the wrong type could block real work until it expires. Mitigation: `send` refuses unknown types, `end` lifts it at once, and expiry is at most 30 days.
- Agents may skip the read step. Mitigation: the ack counts and the steward finding make a missing read visible.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; D1 to D7. No exceptions.

## Open decisions

None open. D1 to D4 in decisions.md are minor and settled; the owner can change any of them when reviewing this PR.
