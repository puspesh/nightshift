---
plan: relay
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Relay and uptime (S13)

## Goal and why

Serves G1, stage 2 item S13. Outside events (a site down, a production deploy) need one small, always-on place that receives them, keeps one key per outage, and holds the write tokens agents must never hold. The spec calls it the relay. The uptime service is the outside check that alerts it. Both follow the pattern the owner set for calendars on 31 Dec: a generic role with swappable providers, starting with the simplest one.

## Scope

- **The relay contract.** Its routes, the fixed fields it accepts and forwards, its keys and its state, written once in docs/adapters.md, independent of where it runs.
- **The relay template.** One dependency-free source file plus a small runtime shim per platform, so the same relay can run on more than one platform. The first runtime is chosen by the owner (open decision O1).
- **The uptime role's first adapter.** It turns the chosen service's webhook into the relay's fixed fields and reads check state through the relay (open decision O2).
- **The core side.** `ns.py relay status|keys` for agents and the steward, the relay's health in status/tools.json, the `relay` block in nightshift.yaml checked by the validator, and the route-table to-do in `/factory` changes.
- **A local relay** that runs the template in-process for tests, so the suite covers the whole path without any outside service.
- **docs/relay-setup.md**: the owner's steps by hand, with exact commands.

## Out of scope

- Starting triage sessions from the relay, the alert task and its API token (S14, after test 1).
- Host routes that act (`rollback`, `promote`) and the host adapter (S15). The relay reserves their names and answers "not built" until S15.
- Any GitHub Action, and Vercel Pro. Neither is used.
- Building anything before the owner approves this plan and answers O1 and O2.

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; O-numbers are open decisions for the owner.

### What the relay does (from the spec, unchanged)

- **Inbound alerts.** It checks each alert is genuine (a shared secret per sender, compared in constant time). Its route table maps each monitor to a factory and a fixed severity. The key is the monitor plus the service's incident id, else its down-since time. A key stays open until the service's recovered event or 24 hours. While open, repeats are dropped except one "still down" every 5 minutes.
- **Inbound deploy events.** Only production deploys in a final state (success, failure, error), keyed by deployment id. Previews and in-between states are dropped.
- **Forwarding.** Only ids, enums and times, never free text (P11). In S13 it stores events for reading. S14 adds calling the alert task.
- **Read routes for agents.** `status` (its version, uptime of the relay itself, counts), `keys` (open and recently closed keys with their times), `uptime` (each check's state, read from the uptime service with the relay's read key). Every call needs the caller's route token. A role is granted single routes (`relay:keys`), as definition.schema.json already allows.
- **State** in the runtime's key-value store, so repeats are dropped across cold starts.
- **Weekly test alert** on the runtime's own timer, marked `test: true`, stored like any alert.
- It is its own project on its platform, and its repo or folder is outside the Claude app's reach, so no agent can change it (spec, "Relay requirements").

### The relay template (D1)

The template lives at `nightshift-core/relay/` in the master repo, and the owner deploys a copy from a release, never from a branch. The deployed copy is in the owner's own platform account, which no agent reaches, so an agent can change the template only through a reviewed PR and the owner's next deploy.

- `relay/core.js`: all logic, as one pure function of (request, store, clock, config) to (response, store writes). No platform calls and no dependencies.
- `relay/runtimes/<name>/`: a few lines that adapt the platform's request, key-value store and timer to `core.js`, plus its deploy config file. Adding a platform is a new folder, with no change to `core.js`.
- `relay/VERSION`. nightshift.yaml's existing `relay.version` records what is deployed. `relay status` reports the deployed version, and the steward flags a difference.
- Tests run `core.js` under `node --test` from pytest (node is in the cloud environment; the test fails, never skips, when node is missing, so a gap is seen).

### The uptime adapter

`adapters/uptime/<provider>/`: `adapter.yaml` with the role's capabilities (`incident_id`, `recovered_event`, `retries_on_error`, `notifies_owner`, `reached_via: relay`) and `inbound.js`, which the relay loads to map that provider's webhook body to the fixed fields (`monitor`, `state` up or down, `incident`, `since`, `test`). Anything else in the body is dropped. `list_checks` and `check_state` go through the relay's `uptime` route. A second provider is a second folder.

### The core side

- `ns.py relay status` and `ns.py relay keys [--open]` call the relay's routes with the role's route token (a network secret, named by kind in tools, never stored) and print the result. They write nothing except the relay's line in status/tools.json (`state`, `response_ms`, `checked_at`), which `status rebuild` keeps.
- The validator checks nightshift.yaml's `relay` block (`url` https, `version`, `routes`) and that every `tool:route` grant names a route in it.
- `/factory new`, `end` and `remove`, for a factory whose type takes alerts, add one owner to-do to the change's checklist: "Add (or remove) the route-table row for <factory> in the relay, then redeploy", with the row to paste. change.json's example already has this shape.
- The local relay (`tests/relay/local_relay.py`) serves `core.js` over localhost through node, for the core's tests and the end-to-end test.

### Open decisions for the owner

**O1: where the relay runs first.** It needs a public https endpoint, a small key-value store and a weekly timer, free, without GitHub Actions or Vercel Pro.

| Option | Cost and limits (checked 31 Dec) | For | Against |
|---|---|---|---|
| A. Cloudflare Workers, free plan | 100,000 requests a day, 10 ms CPU a request, 5 cron triggers, KV store included | Free with no commercial-use limit stated; real timers; tiny code fits the CPU limit; deploys with one command | A new account; `*.workers.dev` must be added to this environment's network allowlist |
| B. Vercel Hobby function | Hobby is for non-commercial use only; cron on Hobby runs at most daily | Same host as the first site (the spec's first idea) | Non-commercial only; a commercial site would force Pro, which is ruled out |
| C. Defer the relay | none | Nothing to run | No alerts or deploy events; S14 and S15 can't start |

Recommendation: **A**, Cloudflare Workers free. Vercel stays the first host for sites (S15); the relay is a separate project anyway. The template's shim keeps B possible later as a second runtime folder.

**O2: the uptime service.** It needs a webhook on down and recovered, an incident id, its own notice to the owner's phone, and a free plan that allows commercial use.

| Option | Free plan (checked 31 Dec) | Open point |
|---|---|---|
| A. Better Stack Uptime | 10 monitors, 3-minute checks, mobile app; commercial use allowed per third-party comparisons | Whether outgoing webhooks are on the free plan: verified in the owner's step 3 before anything is built on it |
| B. UptimeRobot | 50 monitors, 5-minute checks | Sources disagree on commercial use of the free plan, and on webhooks being free |
| C. Choose later | | T3 waits; T1, T2 and T4 can still be built |

Recommendation: **A**, Better Stack, if step 3 confirms webhooks on the free plan; otherwise B, if its free plan allows commercial use and webhooks; otherwise ask again. The adapter folder means a later switch is a new adapter and a `/factory` change.

### What the owner does by hand (docs/relay-setup.md, after T2)

1. Create a Cloudflare account (free). On your computer: `npx wrangler login`.
2. From the released `nightshift-core/relay/runtimes/cloudflare/` folder: `npx wrangler kv namespace create RELAY`, paste the id into `wrangler.toml`, then `npx wrangler secret put` for each secret the setup page lists (the uptime sender's secret and one route token per role), and `npx wrangler deploy`. Note the `https://...workers.dev` URL.
3. In the uptime service: create the monitors, add a webhook to `<url>/in/uptime` with the sender secret, and send its test notification. Confirm it is on the free plan. Install its phone app for its own notices.
4. Add the relay's host to this environment's network allowlist (Claude Code environment settings), so threads can call it.
5. Tell the orchestrator the URL and version: it proposes the `/factory` change that writes `relay` in nightshift.yaml, and you approve it on its card.

### Order with other running work

The core side (T4) changes ns.py, docs/cli.md, docs/config.md, nslib/validate.py and nslib/status.py, which other running tasks also change. Whichever PR merges second merges the base in first, with trailers. T1 to T3 add new folders only, plus docs/adapters.md and docs/formats.md.

## Effects

No task deploys anything: the owner deploys the relay by hand (step 2), so the relay itself is not an agent effect in S13. Each task's code PR is `merge_code_pr`, which merges on the auto rule once this plan is approved (R-10). Calls from agents to the relay's read routes change nothing outside.

## Acceptance checks

Frozen for version 1 (P7).

1. docs/adapters.md describes the relay contract (routes, fixed fields, keys, state, test alert, reserved S15 routes) and the uptime role's first adapter once; docs/formats.md describes the stored events; schemas cover the relay's route table and the inbound fields. Tested.
2. `core.js` under `node --test`: a genuine alert opens a key and a forged one is refused; repeats are dropped except one still-down every 5 minutes; recovered or 24 hours closes the key and the next outage gets a new one; only final production deploys are kept; free text is never stored or returned; each read route needs its route token; reserved routes answer "not built"; the weekly test alert is marked. The tests fail, not skip, without node.
3. The uptime adapter maps the chosen service's documented webhook bodies (down, up, test) to the fixed fields and drops everything else; `check_state` reads through the relay. Tested with recorded sample bodies.
4. `ns.py relay status|keys` work against the local relay and fill tools.json's relay line; the validator refuses a bad `relay` block and a `tool:route` grant for a route the relay lacks; `/factory new` for an alert-taking factory adds the route-table to-do. Tested.
5. An end-to-end test: the local relay receives a down alert, repeats and a recovery, and a role reads the key through `ns.py relay keys`. docs/relay-setup.md has the owner's steps. Generic: no provider name outside adapter and runtime folders; `secrets scan` and the genericity check pass; no secret in any file; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR, and the deployed relay is the owner's own copy, which the owner can stop with `npx wrangler delete`.

- A free plan changes its terms. Mitigation: the runtime and the uptime service are adapters; a switch is a new folder and a `/factory` change.
- A relay that is down hides alerts. Mitigation: the uptime service's own notice reaches the owner first (spec), and `relay status` lands in tools.json, which the control page shows.
- Node missing in some environment. Mitigation: the relay tests fail rather than skip, so it is seen.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

- O1: where the relay runs first (recommended: Cloudflare Workers free).
- O2: the uptime service (recommended: Better Stack, if its free plan has webhooks).
