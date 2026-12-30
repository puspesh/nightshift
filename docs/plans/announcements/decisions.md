# Decisions: announcements

## D1: Ack files are named by role and lead number

- size: minor
- status: settled
- options: name by thread id (the spec's `<thread>`); name by role; name by role and lead number
- choice: `acks/<role>-<lead number>.md`, with the thread id inside
- why: the orchestrator has no thread id of its own, and a replaced lead must ack again without overwriting its predecessor's file. Role and lead number are unique in status/agents.json.
- decided_by: dev-lead
- decided_at: 2026-12-30T13:20:00Z
- supersedes: none
- source: none

## D2: A freeze is a list of effect types, enforced by the effect pre-check

- size: minor
- status: settled
- options: free text only, read by agents; a `holds` list of effect types checked by `effect intent`
- choice: `holds` list, checked in `effect intent`, shown in waiting.json as `held_by_freeze`
- why: effect types are the one generic thing every factory's outside actions share, so one check covers merges, deploys and publishes alike, and a script can only add a refusal, never loosen anything.
- decided_by: dev-lead
- decided_at: 2026-12-30T13:20:00Z
- supersedes: none
- source: none

## D3: Incident effects are told apart by an `incident` field in the effect key

- size: minor
- status: settled
- options: name rollback effect types in code; mark registry entries; read the key's `incident` field
- choice: an effect whose key has an `incident` field is held only if its type is in `holds_in_incident`
- why: the spec's rollback key is "incident key plus target deploy", so incident effects already carry it. No effect type is named in code, and S14 and S15 need nothing new. Revisited if S14 changes the key.
- decided_by: dev-lead
- decided_at: 2026-12-30T13:20:00Z
- supersedes: none
- source: none

## D4: Every agent acks every announcement for it, not only urgent ones

- size: minor
- status: settled
- options: ack urgent ones only (the spec's wording); ack all
- choice: ack all, resend and flag only urgent ones
- why: one rule is simpler for agents, and the read count then means the same thing for every announcement. Resends and flags stay urgent-only, as the spec says.
- decided_by: dev-lead
- decided_at: 2026-12-30T13:20:00Z
- supersedes: none
- source: none

## D5: Ack files are one per thread, as the spec says

- size: minor
- status: settled
- options: role and lead number (D1); thread id
- choice: `acks/<thread>.md`, the thread id from status/agents.json; the one role with no thread id uses its role name
- why: the drift check found D1's reason false: workers and reviewers have no lead number and coders share the role `coder`, so two coders would write one file. The spec names one file per thread.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:10:00Z
- supersedes: D1
- source: reviews/drift-check-2026-12-30.md, finding A1

## D6: A freeze holds only the effect types it names

- size: minor
- status: settled
- options: exempt effects with an `incident` key field (D3); exempt nothing, hold only named types
- choice: hold exactly the named types, with no exemption logic and nothing read from extra key fields
- why: the spec's rule is "a freeze never blocks an incident rollback unless it says so by name". With explicit types only, a rollback is held exactly when named. D3 exempted every incident effect and could be stepped around with an extra key field.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:10:00Z
- supersedes: D3
- source: reviews/drift-check-2026-12-30.md, finding A2

## D7: The CHANGELOG entry is written once, by the integration task

- size: minor
- status: settled
- options: each task adds a line; the integration task writes one entry
- choice: T6 writes one entry under Unreleased
- why: CHANGELOG.md records what a release brings, not each PR, and one writer keeps the parallel tasks off a shared file. Docs that a PR makes stale (cli.md, actions.md, roles) still change in that PR.
- decided_by: dev-lead
- decided_at: 2026-12-30T14:10:00Z
- supersedes: none
- source: none
