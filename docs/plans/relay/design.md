---
plan: relay
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Relay and uptime (S13)

## Goal and why

Serves G1, stage 2 item S13. Outside events (a site down, a production deploy) need one small, always-on place that receives them, keeps one key per outage, and holds the write tokens agents must never hold. The spec calls it the relay. The uptime role detects outages and feeds the relay. Both follow the pattern the owner set for calendars on 31 Dec: a generic role with swappable providers, starting with the simplest one. The owner's answers on 31 Dec: outages are found by built-in checks, with a free outside watcher as backup (R-15), and the relay is built now without a platform, which is chosen later, Cloudflare or Vercel (R-14).

## Scope

- **The relay contract.** Its routes, the fixed fields it accepts and forwards, its keys, its state and what its store must guarantee, written once in docs/adapters.md, with nothing tied to a platform.
- **The relay core.** One dependency-free source file that holds all the logic, plus the interface a platform shim must provide (request in, response out, a store, a clock, a timer). No shim is built here.
- **The uptime role's first adapter, `builtin`** (R-15): the relay checks the targets itself on its timer, so no outside webhook is needed. Outside services come later as adapters, each a folder of its own.
- **The core side.** `ns.py relay health|keys` for agents and the steward, the relay's health in status/tools.json, the `relay` block in nightshift.yaml checked by the validator, and the route-table and outside-watcher to-dos.
- **A local relay** that runs the core in-process for tests, so the suite covers the whole path without any platform or outside service.

## Out of scope

- **The platform** (R-14): the first runtime shim, its deploy config, the deploy itself and the owner's setup steps. They come in a later plan, written when the owner chooses Cloudflare or Vercel. The shim interface below is kept open to both.
- Starting triage sessions from the relay, the alert task and its API token (S14).
- Host routes that act or read deploys (`status`, `deploys`, `logs`, `rollback`, `promote`) and the host role (S15). The relay reserves their names and answers "not built" until S15.
- Any GitHub Action, and Vercel Pro.

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; O-numbers are open decisions for the owner.

### What the relay does

From the spec. Where it runs is decided later (R-14), so nothing here assumes the host or any other platform.

- **Inbound alerts.** It checks each alert is genuine (a shared secret per sender, compared in constant time). Its route table maps each monitor to a factory and a fixed severity. The key is the monitor plus the service's incident id, else its down-since time. A key stays open until the recovered event or 24 hours. While open, repeats are dropped except one "still down" every 5 minutes.
- **Built-in checks**, with the `builtin` uptime adapter (R-15). On its timer the relay requests each target in its route table and compares the answer with the expected status. Two failures in a row open a key with the relay's own incident id, and two passes close it. This feeds the same key logic as an inbound alert, so an outside adapter can replace it later with no change to the rest.
- **Inbound deploy events.** Only production deploys in a final state (success, failure, error), keyed by deployment id. Previews and in-between states are dropped.
- **Forwarding.** Only ids, enums and times, never free text (P11). In S13 it stores events for reading. S14 adds calling the alert task.
- **Routes for agents.** `health` (the relay's own version, store state and counts; renamed from the plan's first draft so it can't be mistaken for the host's deploy status), `keys` (open and recently closed keys with their times) and `uptime` (each check's state). Reserved for S15, answering "not built" until then: the design's host routes `status` (a deploy's state), `deploys`, `logs`, `rollback` and `promote`. Every call needs the caller's route token. A role is granted single routes (`relay:keys`), as definition.schema.json already allows.
- **State.** The store must give read-after-write on one key and survive cold starts, so two repeats close together can't both pass. A platform whose store lacks that guarantee can't host the relay; the later platform plan checks it (on Cloudflare a Durable Object has it and KV doesn't; on Vercel it is to be checked then).
- **Weekly test alert** on the platform's timer, marked `test: true`, stored like any alert.

### The relay core (D1)

The core lives at `nightshift-core/relay/` in the master repo. Whoever deploys it later deploys a copy from a tag of the repo, never from a branch, into the owner's own platform account, which no agent reaches.

- `relay/core.js`: all logic, as one pure function of (request, store, clock, config) to (response, store writes). No platform calls and no dependencies.
- `relay/SHIM.md`: the interface a platform shim provides: turn the platform's request into the core's request object and back; a store with get, put and compare-and-set on one key, read-after-write; the clock; a timer that calls the core's `tick` every 5 minutes and once a week for the test alert; secrets read from the platform's secret store. Cloudflare Workers (with a Durable Object) and a Vercel function are both named as targets the interface must fit, so neither is ruled out.
- `relay/VERSION`. nightshift.yaml's existing `relay.version` records what is deployed. `relay health` reports the deployed version, and the steward flags a difference.
- Tests run `core.js` under `node --test` from pytest (node is in the cloud environment; the test fails, never skips, when node is missing, so a gap is seen).

### The uptime adapter

`adapters/uptime/<name>/`: `adapter.yaml` with the role's capabilities (`incident_id`, `recovered_event`, `retries_on_error`, `notifies_owner`, `reached_via: relay`). For an outside service it also holds `inbound.js`, which maps that service's webhook body to the fixed fields (`monitor`, `state` up or down, `incident`, `since`, `test`) and drops the rest. `list_checks` and `check_state` go through the relay's `uptime` route.

The first adapter is `builtin` (R-15): its checks run inside the relay (above), `incident_id` is the relay's own, `recovered_event: true`, `notifies_owner: false`. Because the relay can't tell the owner it is down, `/factory` raises a setup to-do for an outside watcher that checks the sites and the relay's `health` URL and notices the owner directly (UptimeRobot's free plan was suggested; whether it notifies by email, phone or both is unconfirmed, so the to-do names the need, not the service). A second adapter for an outside service is a second folder.

### The core side

- `ns.py relay health` and `ns.py relay keys [--open]` call the relay's routes with the role's route token (a network secret, named by kind in tools, never stored) and print the result. They write nothing except the relay's line in status/tools.json (`state`, `response_ms`, `checked_at`), which `status rebuild` keeps.
- The validator checks nightshift.yaml's `relay` block (`url` https, `version`, `routes`) and that every `tool:route` grant names a route in it.
- `/factory new`, `end` and `remove`, for a factory whose type takes alerts, add one owner to-do to the change's checklist: "Add (or remove) the route-table row for <factory> in the relay, then redeploy", with the row to paste. change.json's example already has this shape. The to-dos are built in nslib/setup_todos.py, where every other setup to-do is, and an uptime adapter with `notifies_owner: false` adds the outside-watcher to-do there too.
- The local relay (`tests/relay/local_relay.py`) serves `core.js` over localhost through node, with an in-memory store that meets the store guarantee, for the core's tests and the end-to-end test. It is the only shim in this plan, and it is for tests.

### The owner's answers (31 Dec)

- **R-15, how outages are found:** built-in checks, with a free outside watcher as backup. Facts behind the card: no free uptime plan was confirmed to send webhooks; Better Stack's free plan is "Free for personal use" ([pricing](https://betterstack.com/pricing)); UptimeRobot's free plan says "Good for personal and commercial projects", and webhooks are on its Team plan at $39 a month billed yearly ([pricing](https://uptimerobot.com/pricing/)).
- **R-14, where the relay runs:** build the capability now and choose Cloudflare or Vercel later. Facts kept for that later plan: Cloudflare Workers free allows 100,000 requests a day, 5 cron triggers and 50 subrequests a request ([limits](https://developers.cloudflare.com/workers/platform/limits/)); its Durable Objects are on the free plan with 100,000 rows written a day ([pricing](https://developers.cloudflare.com/durable-objects/platform/pricing)); its KV allows 1,000 writes a day and is eventually consistent ([KV limits](https://developers.cloudflare.com/kv/platform/limits/)); commercial use on its free plan is unconfirmed. Vercel Hobby is non-commercial, per the project's earlier research, not rechecked.

### Order with other running work

The core side (T4) changes ns.py, docs/cli.md, docs/config.md, nslib/validate.py and nslib/status.py, which other running tasks also change. Whichever PR merges second merges the base in first, with trailers. T1 to T3 add new folders only, plus docs/adapters.md and docs/formats.md.

## Effects

No task deploys anything, and nothing is deployed in S13: the platform plan comes later. Tests call only the local relay. Each task's code PR is `merge_code_pr`, which merges on the auto rule once this plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7).

1. docs/adapters.md describes the relay contract (routes, fixed fields, keys, state, test alert, the store's guarantee, reserved S15 routes) and the uptime role's first adapter once; docs/formats.md describes the stored events; schemas cover the relay's route table and the inbound fields. Tested.
2. `core.js` under `node --test`: a genuine alert opens a key and a forged one is refused; repeats are dropped except one still-down every 5 minutes; recovered or 24 hours closes the key and the next outage gets a new one; only final production deploys are kept; free text is never stored or returned; each route needs its route token; `status`, `deploys`, `logs`, `rollback` and `promote` answer "not built"; two repeats close together can't both pass; the weekly test alert is marked. The tests fail, not skip, without node.
3. The first uptime adapter: for `builtin`, two failed checks open a key and two passes close it, a slow or wrong answer counts as a failure, and `check_state` reads through the relay; for an outside service, its documented webhook bodies (down, up, test) map to the fixed fields and everything else is dropped. Tested.
4. `ns.py relay health|keys` work against the local relay and fill tools.json's relay line; the validator refuses a bad `relay` block and a `tool:route` grant for a route the relay lacks; `/factory new` for an alert-taking factory adds the route-table to-do, and the outside-watcher to-do when the adapter doesn't notify the owner. Tested.
5. An end-to-end test: the local relay's built-in checks see a target go down, repeat and recover, and a role reads the key through `ns.py relay keys`. relay/SHIM.md names what a platform must give, and the contract names no platform. Generic: no provider name in code, schemas or tests; `secrets scan` and the genericity check pass; no secret in any file; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. Nothing is deployed.

- The chosen platform's store can't give read-after-write. Mitigation: the store guarantee is part of the contract and SHIM.md, so the platform plan checks it before anything is deployed.
- No relay runs until the platform plan, so no alert reaches agents before then. Until then the outside watcher's notice is the owner's signal, as the owner chose.
- A relay that is down can't report itself, and built-in checks come from one place. Mitigation: the outside watcher checks the sites and the relay's `health` URL and tells the owner directly; `relay health` also lands in tools.json, which the control page shows.
- Node missing in some environment. Mitigation: the relay tests fail rather than skip, so it is seen.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. The owner answered both choices (R-14, R-15). D1 is minor and settled.
