---
plan: host
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# The host role, rollback and host readings (S15)

## Goal and why

Serves G1, stage 2 item S15. A website factory has one auto action, rolling back to the previous deploy, and needs the host's status, deploys and logs, all without any agent holding a host key (spec, "Outside services" and "Events and incidents"). The host role and its manifest schema exist (docs/adapters.md, schemas/adapters/host.schema.json); this plan builds the general flow on top of them and tests it against a fake host. No real provider is built: the relay's platform is open (R-14), and the first real host adapter waits on the host test and the owner's host plan.

## Scope

- **The host routes in the relay core**: `status`, `deploys`, `logs`, `rollback`, `promote`, replacing S13's "not built". The core calls a host backend through the shim interface (SHIM.md gains `host.*` calls, one per operation in docs/adapters.md). Rollback and promote need a route token, an effect key, and refuse a test key, a second change while one is running (`one_change_at_a_time`) and a target beyond `rollback_depth`.
- **Deploy events in**: the `deploy` route keeps only production deploys in a final state (success, failure, error), keyed by deploy id, and fires triage like an alert (S14), never urgent.
- **A fake host** for tests: `adapters/host/fake/`, an in-memory host with deploys, a live pointer, logs with a retention, and switches for a failing check, a refused rollback and a hold after rollback. Its manifest declares every capability, so the tests run both settings of each.
- **The effects**: registry entries `rollback_previous` (may be auto) and `promote` (approval only), with their pre-checks, keys, verification by another agent through `status`, and undo.
- **The rollback pre-check**: `ns.py host precheck --factory F` answers yes only when the live target fails its check, the failure began within `rollback_window` after the newest deploy, the previous deploy passed its check, it is within `rollback_depth`, and the one plan behind the newest deploy says "safe to roll back: yes". Otherwise no, with the reason, and the lead raises a "now" to-do. A merge the owner made by hand, a one-row plan or several merges in one deploy give no.
- **After a rollback**: with `hold_after_rollback`, an announcement "deploys frozen until promote" to every factory on that host target, and one to-do to merge the fix or a revert and then promote it; a merge during the freeze reports `blocked: frozen`. Other factories' work in the rolled-back deploy is marked reverted in their run records and their leads are told. With `log_retention` under a day, the lead saves logs into the incident file at once (S14's `incident add`).
- **The rollback window moves to the effect**: `rollback_window` becomes a setting of the `rollback_previous` effect in the definition, as the genericity check has carried since stage 1; `incident.rollback_window` is still read when it is set, so no definition breaks, and docs/config.md and docs/genericity-check.md say so.
- **Host readings**: `ns.py host status|deploys|logs` for leads and reviewers through the relay; the live deploy and its check in the factory's status.json readings; the steward's daily check compares the host's deploys with the ledger and flags a deploy with no merge or rollback event.

## Out of scope

- A real host adapter (Vercel or any other), its tokens, and the relay's platform. Both come in later plans: the host adapter after the host test (tests 3 and 4) and the owner's host plan, the platform after R-14's choice.
- Preview per branch, which the reviewer reads from the code host's PR today.
- Automatic rollback by the relay when no agent answers (an open question for the owner in the spec).

## Design

### What can't be tested here (flagged)

- **Whether the real host allows rollback through its API on the plan the owner uses.** The spec cites one report (Oct 2026) that Vercel Hobby's endpoint returned 402. The website factory's only auto action depends on it. Until the real adapter passes the host test, its manifest leaves `rollback` out, and the general flow already falls back to "the owner rolls back by hand" (docs/adapters.md, host).
- **Whether the host deploys commits authored as the owner from agents** (`deploys_commit_authors`), and the real deploy event's shape. Both are host-test items.
- Everything else (pre-check, freeze, promote, readings, steward check) is tested in full against the fake host.

### Order with other running work

Relay v1 and incidents v1 are merged, so nothing blocks T1. relay/core.js already reserves the five host routes as "not built"; T2 replaces that. The effects, status and steward changes touch registry/, effects.py, status.py, steward.py and docs/cli.md, which other plans also change: whichever PR merges second merges the base in first, with trailers.

## Effects

No task makes an outside effect: rollback and promote run only against the fake host in tests. Each task's code PR is `merge_code_pr`, merged on the auto rule once this plan is approved (R-10). The new registry entries are files in the repo; they only act once a factory with a real host uses them.

## Acceptance checks

Frozen for version 1 (P7).

1. relay/core.js under `node --test` against the fake host: each host route needs its token; rollback and promote need an effect key and refuse a repeated key, a test key, a second change while one runs and a target past `rollback_depth`; only final production deploy events are kept and fire triage as not urgent. Fails, not skips, without node.
2. adapters/host/fake/ validates against the host schema and supports each operation, with switches for every capability; registry entries `rollback_previous` and `promote` validate, and `promote` can never be auto. Tested.
3. `ns.py host precheck` gives yes only in the one case above and the right no reason in each other case, including a hand merge, a one-row plan and a deploy holding several merges; it reads `rollback_window` from the effect's setting, or from `incident.rollback_window` when only that is set. Tested.
4. After a rollback with `hold_after_rollback`: the freeze announcement, one promote to-do, `blocked: frozen` for a merge during the freeze, reverted marks in other factories' run records, and the logs saved when retention is short. `host status|deploys|logs` fill status.json readings; the steward flags a deploy with no ledger event. Tested.
5. An end-to-end test: the fake host's newest deploy breaks the target, the alert reaches a fake standing lead (S14 path), the pre-check passes, the rollback runs through the relay as an auto effect with intent, done and a check by another role through `status`, the freeze is announced, a fix merges and the owner's promote clears it; a test alert runs the pre-check and never rolls back. No provider name in code, schemas or tests outside adapters/host/fake/; whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. Nothing is deployed.

- **An alert session with no project files** (open, not tested). In the only real outside-started test (30 Dec) the session had no project files, so it couldn't read roles/triage.md or run `ns.py triage line`. Mitigation: the alert task's own prompt carries the triage steps and the line format in full (incidents T4), and the platform plan's first real alert is the test. Until then the risk stays open.
- **The fire limit's window.** The relay counts fires over 10 minutes, and the platform's limit was measured per hour (30 an hour per task, 29 Dec). The platform plan sets `fire_limit` for a 10-minute window from the hourly limit, with room for the weekly test (reviewer's note on PR 214).
- The real host can't roll back through its API on the owner's plan. Mitigation: the manifest leaves `rollback` out and the flow falls back to the owner's hand rollback; the website factory then has no auto action until it can.
- The fake host hides a real host's behaviour. Mitigation: every capability is a switch tested both ways, and the real adapter's plan reruns check 5 against the host test project.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## What this plan needs from the owner

Only the approval. It builds and tests against a fake host, so it needs no host choice, token or test site, and nothing is deployed.

The real host adapter comes in a later plan, which will need these from the owner:

1. The first host and its plan (paid or free). The rollback API may not work on a free plan.
2. A throwaway private repo and host project for the host test (the host test's steps are written), with one PR merged and one rollback tried.
3. A host API token, stored as a relay secret, never given to an agent.
4. The relay's platform (R-14), which the host routes run on.
5. Whether the relay may roll back on its own when no agent answers. The spec leaves this open.

## Open decisions

None for the owner. D1 is minor and settled.
