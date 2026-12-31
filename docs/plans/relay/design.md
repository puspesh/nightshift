---
plan: relay
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Relay and uptime (S13)

## Goal and why

Serves G1, stage 2 item S13. Outside events (a site down, a production deploy) need one small, always-on place that receives them, keeps one key per outage, and holds the write tokens agents must never hold. The spec calls it the relay. The uptime role detects outages and feeds the relay. Both follow the pattern the owner set for calendars on 31 Dec: a generic role with swappable providers, starting with the simplest one.

## Scope

- **The relay contract.** Its routes, the fixed fields it accepts and forwards, its keys, its state and what its store must guarantee, written once in docs/adapters.md, independent of where it runs.
- **The relay template.** One dependency-free source file plus a small runtime shim per platform, so the same relay can run on more than one platform. The first runtime is the owner's choice (O1).
- **The uptime role's first adapter.** Recommended: `builtin`, where the relay checks the targets itself on its own timer, so no outside webhook is needed (O2). Outside services come later as adapters, each a folder of its own.
- **The core side.** `ns.py relay health|keys` for agents and the steward, the relay's health in status/tools.json, the `relay` block in nightshift.yaml checked by the validator, and the route-table and setup to-dos.
- **A local relay** that runs the template in-process for tests, so the suite covers the whole path without any outside service.
- **docs/relay-setup.md**: the owner's steps by hand. Provider-specific commands live in the chosen runtime's and adapter's own README, which the setup page links.

## Out of scope

- Starting triage sessions from the relay, the alert task and its API token (S14, after test 1).
- Host routes that act (`rollback`, `promote`) and the host adapter (S15). The relay reserves their names and answers "not built" until S15.
- Any GitHub Action, and Vercel Pro. Neither is used.
- Building anything before the owner approves this plan and answers O1 and O2.

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; O-numbers are open decisions for the owner.

### What the relay does

From the spec, with one change the owner decides in O1: the spec puts the relay on the host, and option A runs it on another platform.

- **Inbound alerts.** It checks each alert is genuine (a shared secret per sender, compared in constant time). Its route table maps each monitor to a factory and a fixed severity. The key is the monitor plus the service's incident id, else its down-since time. A key stays open until the recovered event or 24 hours. While open, repeats are dropped except one "still down" every 5 minutes.
- **Built-in checks**, with the `builtin` uptime adapter (O2 option A). On its timer the relay requests each target in its route table and compares the answer with the expected status. Two failures in a row open a key with the relay's own incident id, and two passes close it. This feeds the same key logic as an inbound alert, so an outside adapter can replace it later with no change to the rest.
- **Inbound deploy events.** Only production deploys in a final state (success, failure, error), keyed by deployment id. Previews and in-between states are dropped.
- **Forwarding.** Only ids, enums and times, never free text (P11). In S13 it stores events for reading. S14 adds calling the alert task.
- **Routes for agents.** `health` (the relay's own version, store state and counts; renamed from the plan's first draft so it can't be mistaken for the host's deploy status), `keys` (open and recently closed keys with their times) and `uptime` (each check's state). Reserved for S15, answering "not built" until then: the design's host routes `status` (a deploy's state), `deploys`, `logs`, `rollback` and `promote`. Every call needs the caller's route token. A role is granted single routes (`relay:keys`), as definition.schema.json already allows.
- **State.** The store must give read-after-write on one key and survive cold starts, so two repeats close together can't both pass. A store without that guarantee is refused by the runtime's shim at deploy time.
- **Weekly test alert** on the runtime's own timer, marked `test: true`, stored like any alert.

### The relay template (D1)

The template lives at `nightshift-core/relay/` in the master repo, and the owner deploys a copy from a release, never from a branch. The deployed copy is in the owner's own platform account, which no agent reaches, so an agent can change the template only through a reviewed PR and the owner's next deploy.

- `relay/core.js`: all logic, as one pure function of (request, store, clock, config) to (response, store writes). No platform calls and no dependencies.
- `relay/runtimes/<name>/`: a few lines that adapt the platform's request, key-value store and timer to `core.js`, plus its deploy config file. Adding a platform is a new folder, with no change to `core.js`.
- `relay/VERSION`. nightshift.yaml's existing `relay.version` records what is deployed. `relay health` reports the deployed version, and the steward flags a difference.
- The owner deploys from a tag of the master repo (the release zip holds only the skill folder), and docs/relay-setup.md names the tag.
- Tests run `core.js` under `node --test` from pytest (node is in the cloud environment; the test fails, never skips, when node is missing, so a gap is seen).

### The uptime adapter

`adapters/uptime/<name>/`: `adapter.yaml` with the role's capabilities (`incident_id`, `recovered_event`, `retries_on_error`, `notifies_owner`, `reached_via: relay`). For an outside service it also holds `inbound.js`, which maps that service's webhook body to the fixed fields (`monitor`, `state` up or down, `incident`, `since`, `test`) and drops the rest. `list_checks` and `check_state` go through the relay's `uptime` route.

The first adapter, if O2 is A, is `builtin`: its checks run inside the relay (above), `incident_id` is the relay's own, `recovered_event: true`, `notifies_owner: false`. Because the relay can't tell the owner it is down, `/factory` raises a setup to-do for an outside watcher that notices the owner directly (O2, part 2). A second adapter for an outside service is a second folder.

### The core side

- `ns.py relay health` and `ns.py relay keys [--open]` call the relay's routes with the role's route token (a network secret, named by kind in tools, never stored) and print the result. They write nothing except the relay's line in status/tools.json (`state`, `response_ms`, `checked_at`), which `status rebuild` keeps.
- The validator checks nightshift.yaml's `relay` block (`url` https, `version`, `routes`) and that every `tool:route` grant names a route in it.
- `/factory new`, `end` and `remove`, for a factory whose type takes alerts, add one owner to-do to the change's checklist: "Add (or remove) the route-table row for <factory> in the relay, then redeploy", with the row to paste. change.json's example already has this shape. The to-dos are built in nslib/setup_todos.py, where every other setup to-do is, and an uptime adapter with `notifies_owner: false` adds the outside-watcher to-do there too.
- The local relay (`tests/relay/local_relay.py`) serves `core.js` over localhost through node, for the core's tests and the end-to-end test.

### Open decisions for the owner

The owner answers O1 and O2 on a card first. The lead then writes the chosen folder names into this plan, the reviewer confirms that change, and only then is the plan frozen and put on its approval card. So the approval covers one exact plan.

Sources were read on 31 Dec 2026. "Unconfirmed" means no page said it either way.

**O1: where the relay runs first.** It needs a public https endpoint, a store with read-after-write, and a timer, free, without GitHub Actions or Vercel Pro.

| Option | Facts | Source |
|---|---|---|
| A. Cloudflare Workers free, with a SQLite-backed Durable Object as the store | 100,000 requests a day, 10 ms CPU a request, 5 cron triggers, 50 subrequests a request | [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) |
| | Durable Objects are on the free plan: 100,000 requests, 100,000 rows written and 5 million rows read a day, 5 GB stored | [DO pricing](https://developers.cloudflare.com/durable-objects/platform/pricing), [free tier note](https://developers.cloudflare.com/changelog/post/2025-04-07-durable-objects-free-tier/) |
| | Its other store, KV, is not used: 1,000 writes a day and writes can take 60 seconds or more to be seen | [KV limits](https://developers.cloudflare.com/kv/platform/limits/), [how KV works](https://developers.cloudflare.com/kv/concepts/how-kv-works/) |
| | Commercial use of the free plan: unconfirmed | |
| | Not on the host the spec names, so this changes the design ("a small relay function that Puspesh runs on the host") | |
| B. Vercel Hobby function | Non-commercial use only, per the project's earlier research; cron frequency on Hobby not rechecked today | earlier research, unconfirmed today |
| C. Defer the relay | No alerts or deploy events; S14 and S15 can't start | |

What A means in practice: with built-in checks every 5 minutes, one target costs about 288 timer runs and a few writes a day (writes only on a change of state), far under the free limits. The 5 cron triggers are enough for the check timer and the weekly test.

Recommendation: **A**.

**O2: how outages are detected.** The alert path needs an event on down and on recovered. The owner also needs a notice that doesn't depend on the relay.

| Option | Facts | Source |
|---|---|---|
| A. Built-in checks in the relay (`builtin` adapter), plus a free outside watcher that only notifies the owner | No webhook needed. Weak point: a relay that is down can't report itself, and its checks come from one place. The outside watcher covers that: it checks the sites and the relay's `health` URL and tells the owner directly. No webhook is needed from it | |
| | Candidate watcher, UptimeRobot free: 50 monitors, 5-minute checks, "Good for personal and commercial projects"; which notice channels are on the free plan is unconfirmed (the page lists email for plans generally) | [UptimeRobot pricing](https://uptimerobot.com/pricing/) |
| B. An outside service with webhooks, on a paid plan | UptimeRobot lists webhooks on its Team plan at $39 a month billed yearly ($46 monthly) | [UptimeRobot pricing](https://uptimerobot.com/pricing/) |
| | Whether it can send a shared secret the relay checks: unconfirmed | |
| C. A free outside service with webhooks | None confirmed. Better Stack's free plan is "Free for personal use" and lists webhooks only under paid Uptime. UptimeRobot's free plan shows "Only 5 integrations", with webhooks on Team | [Better Stack pricing](https://betterstack.com/pricing), [UptimeRobot pricing](https://uptimerobot.com/pricing/) |

Recommendation: **A**. It follows "start with basic", costs nothing, and keeps the owner's own notice outside the relay. A paid service (B) can be added later as a second adapter, with no change to the rest.

### What the owner does by hand (docs/relay-setup.md, after T2)

With O1 A and O2 A. The exact commands live in the runtime's README (`relay/runtimes/<name>/README.md`); this is the outline.

1. Create a free account on the chosen platform and sign in to its command-line tool on your computer.
2. From the named tag of the master repo, in the runtime's folder: set one secret per role's route token, list your targets in the route table, and deploy. Note the relay's https URL.
3. Open `<url>/health` and check it answers.
4. Set up the outside watcher: one monitor per site and one for `<url>/health`, with its notice to your email or phone. It needs no webhook.
5. Add the relay's host to this environment's network allowlist (Claude Code environment settings), so threads can call it.
6. Tell the orchestrator the URL and version: it proposes the `/factory` change that writes `relay` in nightshift.yaml, and you approve it on its card.

### Order with other running work

The core side (T4) changes ns.py, docs/cli.md, docs/config.md, nslib/validate.py and nslib/status.py, which other running tasks also change. Whichever PR merges second merges the base in first, with trailers. T1 to T3 add new folders only, plus docs/adapters.md and docs/formats.md.

## Effects

No task deploys anything: the owner deploys the relay by hand (step 2), so the relay itself is not an agent effect in S13. Each task's code PR is `merge_code_pr`, which merges on the auto rule once this plan is approved (R-10). Calls from agents to the relay's read routes change nothing outside.

## Acceptance checks

Frozen for version 1 (P7).

1. docs/adapters.md describes the relay contract (routes, fixed fields, keys, state, test alert, the store's guarantee, reserved S15 routes) and the uptime role's first adapter once; docs/formats.md describes the stored events; schemas cover the relay's route table and the inbound fields. Tested.
2. `core.js` under `node --test`: a genuine alert opens a key and a forged one is refused; repeats are dropped except one still-down every 5 minutes; recovered or 24 hours closes the key and the next outage gets a new one; only final production deploys are kept; free text is never stored or returned; each route needs its route token; `status`, `deploys`, `logs`, `rollback` and `promote` answer "not built"; two repeats close together can't both pass; the weekly test alert is marked. The tests fail, not skip, without node.
3. The first uptime adapter: for `builtin`, two failed checks open a key and two passes close it, a slow or wrong answer counts as a failure, and `check_state` reads through the relay; for an outside service, its documented webhook bodies (down, up, test) map to the fixed fields and everything else is dropped. Tested.
4. `ns.py relay health|keys` work against the local relay and fill tools.json's relay line; the validator refuses a bad `relay` block and a `tool:route` grant for a route the relay lacks; `/factory new` for an alert-taking factory adds the route-table to-do, and the outside-watcher to-do when the adapter doesn't notify the owner. Tested.
5. An end-to-end test: the local relay receives a down alert, repeats and a recovery, and a role reads the key through `ns.py relay keys`. docs/relay-setup.md has the owner's steps. Generic: no provider name outside adapter and runtime folders, which hold their own READMEs with the provider steps (docs/relay-setup.md links them and names no provider); `secrets scan` and the genericity check pass; no secret in any file; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR, and the deployed relay is the owner's own copy, which the owner can stop from the platform's own console.

- A free plan changes its terms. Mitigation: the runtime and the uptime service are adapters; a switch is a new folder and a `/factory` change.
- A relay that is down can't report itself, and built-in checks come from one place. Mitigation: the outside watcher checks the sites and the relay's `health` URL and tells the owner directly; `relay health` also lands in tools.json, which the control page shows.
- Node missing in some environment. Mitigation: the relay tests fail rather than skip, so it is seen.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

- O1: where the relay runs first (recommended: A, Cloudflare Workers free with a Durable Object store).
- O2: how outages are detected (recommended: A, built-in checks plus a free outside watcher that only notifies the owner).
