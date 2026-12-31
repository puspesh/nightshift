# What a platform shim gives the relay core

`core.js` holds all of the relay's logic (docs/adapters.md, "relay"). It calls nothing outside itself. A shim is the small piece of code, one per platform, that runs it there. No shim is built yet: the platform is chosen in a later plan. The only shim so far is the local relay in `tests/relay/local_relay.py`, which is for tests.

The interface has to fit both targets named for that choice: Cloudflare Workers with a Durable Object, and a Vercel function. It assumes nothing else about either.

## The seven things a shim provides

1. **Requests in and out.** Turn the platform's request into the core's request object, `{ method, path, headers, body }`. `headers` uses lowercased names; `body` is the raw text or null. `path` keeps its query string. Call `handle(request, store, clock, config)`, then send its `{ status, body }` back with `body` as JSON. Nothing else is added to the answer.
2. **A store** with three operations on one key:
   - `get(key)` returns `{ value, version }`, or null when the key is empty.
   - `put(key, value)` writes the key.
   - `cas(key, version, value)` writes only if the key's version is still `version` (null for an empty key), and returns true or false.

   The store must give read-after-write on that key and survive cold starts. The core keeps its whole state under one key (`STATE_KEY`). It writes only through `cas` and reads again when `cas` fails, so two repeats that arrive close together can't both pass as the first. A store that can't give compare-and-set with read-after-write can't host the relay, and the platform plan checks this before anything is deployed. The core never calls `put`; a shim may use it to reset the store.
3. **The clock**: a function that returns milliseconds since the epoch. The core never reads the time any other way.
4. **A timer.** It calls `tick("5m", store, clock, config)` every 5 minutes, which closes keys open 24 hours and drops keys closed more than 7 days ago. It also calls `tick("weekly", store, clock, config)` once a week, which stores the test alert marked `test: true`.
5. **Secrets** from the platform's secret store. `config` is `{ table, secret, probe, fire, limits, host }`. `table` is the route table it was deployed with (`schemas/config/relay-routes.schema.json`). `secret(name)` returns the value of `${NAME}`. Values live only in the platform's secret store, never in the table, the repo or a log.
6. **A probe** for the builtin uptime checks (relay/checks.js): `config.probe(url, timeout_ms)` requests the address and resolves to `{ status, ms }`, the answer's status and how long it took, or rejects on a timeout or no answer. It reads no body and is the core's only outside request; `tick("5m")` calls it for each builtin monitor before it reads the store.
7. **A fire**, the alert sender's one call (docs/plans/incidents/design.md): `config.fire(fields)` starts the alert task with `fields` and resolves to `{ ok }`; it rejects, or resolves `{ ok: false }`, when the task didn't start. `fields` holds only ids, enums, times, a count and `test`: `key`, `event`, `kind` (`down` or `still-down`), `factory`, `monitor`, `severity`, `incident`, `since`, `repeat` (the still-down repeats so far), `test` and `fired_at`. The core calls it once for each new key, each still-down repeat, the weekly test alert and each kept deploy event, after the state is written. A deploy's fire has `kind` `deploy`, its final `state` (`success`, `failure` or `error`), `monitor` and `since` null, and is never urgent: an urgent row's deploys fire as `normal`. `config.limits` is `{ at_once, fire_limit }`: `at_once` is nightshift.yaml's `triage.at_once` (1 when unset) and `fire_limit` the platform's own limit for the task (none when unset), both counted over the relay's own calls in the last 10 minutes. A key waiting for an alert (none yet, or its latest refused or failed) keeps a free place ahead of a repeat of a key alerted since, so overlapping outages take turns, and the weekly test alert comes after every waiting real key. Over a limit, the core doesn't call `fire`: it records the fire as refused on the key, keeps the key open, and an outside sender's call gets the error answer `429 fire-refused`; a failed call gets `502 fire-failed`. Neither stops the key or event from being stored. Without `fire`, nothing is fired.
## The host

**A host**, for the host routes: the host adapter's backend (docs/adapters.md, "host"): `config.host` holds one call per host operation, each taking one object and resolving to the adapter's answer, plus `capabilities`, the adapter manifest's capabilities:
- `host.deployStatus({ deploy })` for `deploy_status`;
- `host.listDeploys({ target, since })` for `list_deploys`, resolving to `{ target, live, deploys, changes }`: `deploys` newest first, `changes` the rollbacks and promotes the host has run for the target, each with its `key` and `state` (`running` or `done`);
- `host.preview({ branch })` for `preview`;
- `host.rollback({ target, to, key })` for `rollback` and `host.promote({ deploy, key })` for `promote`, each resolving to `{ live, state }` and treating a repeated `key` as the same change;
- `host.readLogs({ deploy, since })` for `read_logs`.

A refusal rejects with an error whose `kind` is `not_found`, `refused`, `depth`, `busy`, `held` or `down`; the core answers it as `host-<kind>` (404, 409, 422 or 502), and any other failure as `502 host-failed`. The host's write token lives in the platform's secret store and only the backend uses it: no agent holds it. The core calls the host only from the five host routes, `status`, `deploys` and `logs` (GET, with `deploy`, `target` and `since` in the query) and `rollback` and `promote` (POST), and never stores a log line. A `rollback` or `promote` must carry `effect`, the effect's intent id in the ledger. The core keys a rollback by the incident key and the target deploy, and a promote by the target and the deploy. It records each change in its state before it calls the host, and refuses a repeated key or effect, a test, a rollback whose incident key isn't an open uptime key, a second change while one runs when `capabilities.one_change_at_a_time` is set, and a rollback past `capabilities.rollback_depth`.

If the relay stops between recording a change and recording the host's answer, the change stays `pending`. The next change request for that target settles it from the host's own list of changes, never by sending it again:

- If the host lists the change under its key, the relay takes the host's state, `running` or `done`.
- If the list was read without error and has no such change, the change is `failed` and its key free for a new try. This happens only once the change is 2 minutes old, longer than a host call can run, so a call still on its way to the host is never taken for a lost one.
- If the list can't be read, the change stays `pending`.

While a change is pending, rollback and promote on the target are refused as `409 outcome-unknown`, try again, not as a repeat or busy. A host whose list holds no changes can't settle it: after the 2 minutes the change becomes `unknown`, its key held. The answer says so, and the lead raises an urgent to-do for the owner to check the target. A freed key tried again can't run twice either, since the host treats a repeated key as the same change. So `host.listDeploys` should list changes by key. Without `host`, the five routes answer `501 not built` after their token. The only host so far is the fake one in `adapters/host/fake/`, for tests.

## What a shim must not do

- Change, add to or log a request's body. Free text is dropped by the core and must not be kept anywhere else (P11).
- Answer for the core. Every route, the refusals included, comes from `handle`.
- Hold any state outside the store.
- Call the host itself, or give an agent the host's token.

## Deploying

Whoever deploys the relay later deploys a copy of `relay/` from a tag of the repo, never from a branch, into the owner's own platform account, which no agent reaches. `relay/VERSION` is the version that `health` reports. nightshift.yaml's `relay.version` records what is deployed.
