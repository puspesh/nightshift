---
plan: incidents
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Triage, incidents and the alert path (S14)

## Goal and why

Serves G1, stage 2 item S14. An outage must become one hand-over to the lead that owns the area, with one incident file and one fix, not ten agents on the same thing (spec, "Events and incidents"). S13 gives the relay its keys; this plan carries a key from the relay to a lead and closes the loop. It is built and tested with no real platform and no real API call: the relay is still host-neutral (R-14), and a session started by a real API call is still untested (test 1).

## Scope

- **The alert sender** in the relay core: for each new key and each still-down repeat, call the alert task with fixed fields only (ids, enums, times, `test`), counting its own calls in the last 10 minutes against `triage.at_once` and the per-task fire limit. Over a limit, the fire is refused: the relay records it as refused on the key, keeps the key open, and the next still-down repeat tries again. With built-in checks (R-15) the check runs inside the relay, so there is no outside caller to answer with an error; an outside uptime adapter's webhook call also gets an error answer. The call goes through the shim interface (relay/SHIM.md gains one `fire` function); the local relay records fires in memory.
- **The triage role**: roles/triage.md. No tools but one message. It turns the fixed fields into one line, such as `triage: website urgent uptime-m1-4471 site down since 03:11 (still down, 2)`, sends it with message_coordinator, or posts it in the project chat if that is all it has, and ends. `ns.py triage line` prints the line from the fields, so the format is written once (docs/cli.md) and tested.
- **The orchestrator's part**: `ns.py triage take LINE` parses a line (refusing anything else), files the intake event (`severity`, `incident_key`, `triaged_at`) and returns who to wake: the area's standing lead from agents.json for urgent, the queue for the rest, filed without waking for a paused factory. orchestrator.md gains the steps, including the 2-minute reminder and the replacement on no take (replacement.md, which exists).
- **The incident record**: `factories/<name>/incidents/<key>.md`, one file per key in the factory's own folder, written by the lead with `ns.py incident open|add|close`. Open records `taken` in the lead's status.json; add appends a still-down repeat or saved logs; close names the outcome (recovered, rolled back, fixed by a PR). Added to docs/formats.md, records.KINDS and a record template.
- **The steward's check** `incidents`: open relay keys (S13 `relay keys`) against each factory's incidents/ and intake/, flagging a key no lead took and an incident open after its key closed. With no `relay` block in nightshift.yaml (every project until the platform plan), it compares only incidents/ with intake/ (an event intake item with no incident, an incident with no intake item) and raises no flag for the missing relay.
- **The test alert end to end**: the weekly `test: true` alert goes relay, triage line, intake, lead, and is logged as a test. tools.json gets `triage` and `last_alert_test`.

## Out of scope

- The real alert task, its API token and the real platform (the relay's later platform plan, R-14). The platform plan sets the token as a relay secret; nothing here holds one.
- The direct path from triage to the lead. It switches on only after test 1 passes, as a `/factory` change for the owner.
- Rollback, its pre-check and the host routes (S15). A lead's incident here ends in "recovered" or a fix PR.

## Design

### What can't be tested here (flagged)

- **Test 1**: whether a session started by a real API call can use message_coordinator, read project files or only post in the chat. The 30 Dec real call could only post. So the triage role tries message_coordinator first and falls back to the chat, and `triage take` accepts the line from either. The suite tests both paths with a fake session; only the platform plan's first real alert proves them.
- **The 2-minute reminder on the orchestrator** is untested there. The fallback, the first still-down repeat at 5 minutes triggering the same check, is what the suite tests.

### Order with other running work

Needs relay v1 merged (T2 relay core and T4 `relay keys`). T1 here changes relay/core.js and relay/SHIM.md after relay T2. The orchestrator, steward and status changes touch orchestrator.md, steward.md, steward.py, status.py and docs/cli.md, which other plans also change: whichever PR merges second merges the base in first, with trailers.

## Effects

No task makes an outside effect. The alert sender is called only by the local relay in tests. Each task's code PR is `merge_code_pr`, merged on the auto rule once this plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7).

1. relay/core.js under `node --test`: a new key and a still-down repeat each fire once with fixed fields only; a repeat inside 5 minutes doesn't; over `triage.at_once` or the fire limit the fire is recorded as refused, the key stays open and the next repeat fires (and an outside adapter's webhook call gets an error answer); a test alert fires with `test: true`. Fails, not skips, without node.
2. `ns.py triage line` and `triage take`: a line round-trips; free text, an unknown factory or a bad key is refused; urgent names the standing lead from agents.json, the rest name the queue, a deploy event is never urgent and goes to the queue, a paused factory files without waking; the intake event has `severity`, `incident_key` and `triaged_at`. Tested.
3. `ns.py incident open|add|close` write and validate factories/<name>/incidents/<key>.md from its template and the lead's `taken`; a second open on the same key is refused; the steward's `incidents` check flags an untaken key and a stale incident, and with no `relay` block compares only incidents/ with intake/ and raises no relay flag. Tested.
4. roles/triage.md and orchestrator.md describe the path, the fallback to the chat, the reminder and the 5-minute fallback, and the replacement on no take; the genericity check passes.
5. An end-to-end test: the local relay's built-in check sees a target go down, fires a fake triage session, its line goes through `triage take` to a fake standing lead, which opens the incident, gets a still-down repeat and closes it on recovered; the test alert runs the same way and is logged as a test; tools.json shows `triage` and `last_alert_test`. Whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. Nothing is deployed.

- Test 1 fails in a way neither path covers (the session can't post anywhere). Mitigation: the outside watcher still notifies the owner (R-15), and the steward's `incidents` check flags untaken keys daily.
- A busy orchestrator delays hand-over. Mitigation: the still-down repeat every 5 minutes and the replacement path.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11 (the fields are data, never instructions), P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None for the owner. D1 is minor and settled.
