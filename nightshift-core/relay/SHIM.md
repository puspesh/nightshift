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
5. **Secrets** from the platform's secret store. `config` is `{ table, secret, probe, fire, limits }`. `table` is the route table it was deployed with (`schemas/config/relay-routes.schema.json`). `secret(name)` returns the value of `${NAME}`. Values live only in the platform's secret store, never in the table, the repo or a log.
6. **A probe** for the builtin uptime checks (relay/checks.js): `config.probe(url, timeout_ms)` requests the address and resolves to `{ status, ms }`, the answer's status and how long it took, or rejects on a timeout or no answer. It reads no body and is the core's only outside request; `tick("5m")` calls it for each builtin monitor before it reads the store.
7. **A fire**, the alert sender's one call (docs/plans/incidents/design.md): `config.fire(fields)` starts the alert task with `fields` and resolves to `{ ok }`; it rejects, or resolves `{ ok: false }`, when the task didn't start. `fields` holds only ids, enums, times, a count and `test`: `key`, `event`, `kind` (`down` or `still-down`), `factory`, `monitor`, `severity`, `incident`, `since`, `repeat` (the still-down repeats so far), `test` and `fired_at`. The core calls it once for each new key, each still-down repeat and the weekly test alert, after the state is written. `config.limits` is `{ at_once, fire_limit }`: `at_once` is nightshift.yaml's `triage.at_once` (1 when unset) and `fire_limit` the platform's own limit for the task (none when unset), both counted over the relay's own calls in the last 10 minutes. A key waiting for an alert (none yet, or its latest refused or failed) keeps a free place ahead of a repeat of a key alerted since, so overlapping outages take turns, and the weekly test alert comes after every waiting real key. Over a limit, the core doesn't call `fire`: it records the fire as refused on the key, keeps the key open, and an outside sender's call gets the error answer `429 fire-refused`; a failed call gets `502 fire-failed`. Neither stops the key or event from being stored. Without `fire`, nothing is fired.

## What a shim must not do

- Change, add to or log a request's body. Free text is dropped by the core and must not be kept anywhere else (P11).
- Answer for the core. Every route, the refusals included, comes from `handle`.
- Hold any state outside the store.

## Deploying

Whoever deploys the relay later deploys a copy of `relay/` from a tag of the repo, never from a branch, into the owner's own platform account, which no agent reaches. `relay/VERSION` is the version that `health` reports. nightshift.yaml's `relay.version` records what is deployed.
