// The relay core (docs/adapters.md, "relay"; decision D1 of plan relay v1).
//
// All of the relay's logic, with no dependencies and no platform calls. A platform shim
// (relay/SHIM.md) turns its requests, store, clock, timer and secrets into the ones used here.
//
//   step(request, state, now, config)  -> { response, state }     pure: same input, same output
//   handle(request, store, clock, config) -> response              read, step, compare-and-set
//   tick(schedule, store, clock, config) -> { changed }            the timer: "5m" or "weekly"
//
// request:  { method, path, headers: { lowercased name: value }, body: string or null }
// response: { status, body: object }  (the shim sends body as JSON)
// state:    the whole relay state, kept under one store key, so one compare-and-set covers a request
// store:    { get(key) -> { value, version } or null, cas(key, version or null, value) -> true or false }
// clock:    () -> milliseconds since the epoch
// config:   { table: the route table (schemas/config/relay-routes.schema.json),
//             secret(name) -> the value of ${NAME} from the platform's secret store,
//             probe(url, timeoutMs) -> { status, ms }, the builtin checks' one outside request,
//             fire(fields) -> { ok }, starts the alert task with fixed fields (the alert sender),
//             limits: { at_once, fire_limit }, its own fires allowed in any 10 minutes,
//             host: the host backend, one call per host operation (SHIM.md, "The host"), or none }
//
//   The host routes (status, deploys, logs, rollback, promote) call the host, so they run in
//   handle, never in step: step answers them only when there is no host ("not built").
//
// An ES module, so both kinds of runtime load it as it is. Its one import is relay/checks.js,
// the builtin uptime checks, which sit beside it and are deployed with it.
//
// Only ids, enums, times and booleans are stored or returned, never free text (P11). Anything
// else a sender posts is dropped; a field that isn't an id or a time refuses the event.

import { applyResults, builtinMonitors, probeAll } from "./checks.js";

const VERSION = "0.1.0";
const STATE_KEY = "relay-state";
const BUILT = ["health", "keys", "uptime"];
const HOST_ROUTES = ["status", "deploys", "logs", "rollback", "promote"];
const HOST_READS = ["status", "deploys", "logs"];
const HOST_CHANGES = ["rollback", "promote"];
const LIVE_CHANGE = ["pending", "running"]; // a change the host hasn't finished: it holds the target
// A pending change is recorded before the host is called. If the relay stops before it records the
// host's answer, the next change request for the target settles it from the host's own list of
// changes, never by sending it again. One the host doesn't list counts as never made only after
// this long, longer than any host call can run on a relay platform, so a call still on its way to
// the host is never taken for a lost one.
const PENDING_GRACE_MS = 2 * 60 * 1000;
const HOST_ERRORS = { not_found: 404, refused: 409, busy: 409, held: 409, depth: 422, down: 502 };
const STILL_DOWN_MS = 5 * 60 * 1000;
const KEY_OPEN_MS = 24 * 60 * 60 * 1000;
const KEEP_CLOSED_MS = 7 * 24 * 60 * 60 * 1000;
const FINAL_DEPLOY = ["success", "failure", "error"];
const REF = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const NAME = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const TIME = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$/;
const SECRET_REF = /^\$\{([A-Z][A-Z0-9_]{2,63})\}$/;
const CAS_TRIES = 8;
const FIRE_WINDOW_MS = 10 * 60 * 1000;
const FIRED = ["opened", "still-down", "test"]; // what an uptime event fires the alert task for

function emptyState() {
  return { seq: 0, keys: [], events: [], checks: {} };
}

function iso(ms) {
  return new Date(ms).toISOString().replace(/\.[0-9]{3}Z$/, "Z");
}

function reply(status, body) {
  return { status, body };
}

// Constant-time comparison of two strings: the time taken doesn't depend on where they differ.
function sameSecret(given, expected) {
  if (typeof given !== "string" || typeof expected !== "string" || expected.length === 0) return false;
  const a = new TextEncoder().encode(given); // TextEncoder is in every JavaScript runtime
  const b = new TextEncoder().encode(expected);
  let diff = a.length ^ b.length;
  for (let i = 0; i < b.length; i++) diff |= (i < a.length ? a[i] : 0) ^ b[i];
  return diff === 0;
}

function secretValue(config, ref) {
  const m = SECRET_REF.exec(ref || "");
  if (!m || typeof config.secret !== "function") return null;
  const value = config.secret(m[1]);
  return typeof value === "string" && value.length > 0 ? value : null;
}

function presented(request) {
  const auth = (request.headers || {})["authorization"] || "";
  return auth.startsWith("Bearer ") ? auth.slice(7) : null;
}

function nextId(state, nowMs) {
  state.seq += 1;
  const stamp = iso(nowMs).replace(/[-:]/g, "");
  return `ev-${stamp}-${String(state.seq).padStart(4, "0")}`;
}

function uniqueKeyId(state, base) {
  const taken = new Set(state.keys.map((k) => k.id));
  if (!taken.has(base)) return base;
  for (let n = 2; ; n++) if (!taken.has(`${base}:${n}`)) return `${base}:${n}`;
}

function openKey(state, monitor) {
  return state.keys.find((k) => k.monitor === monitor && k.closed_at === null && !k.test);
}

// Keys open for 24 hours close; keys closed more than 7 days ago go, with their events.
function expire(state, nowMs) {
  let changed = false;
  for (const k of state.keys) {
    if (k.closed_at === null && Date.parse(k.opened_at) + KEY_OPEN_MS <= nowMs) {
      k.closed_at = iso(Date.parse(k.opened_at) + KEY_OPEN_MS);
      k.closed_by = "timeout";
      changed = true;
    }
  }
  const gone = new Set(state.keys.filter((k) => k.closed_at !== null &&
    Date.parse(k.closed_at) + KEEP_CLOSED_MS <= nowMs).map((k) => k.id));
  if (gone.size) {
    state.keys = state.keys.filter((k) => !gone.has(k.id));
    state.events = state.events.filter((e) => !gone.has(e.outage));
    changed = true;
  }
  return expireChanges(state, nowMs) || changed;
}

function store(state, key, event) {
  state.events.push(event);
  key.events.push(event.id);
}

// An uptime change for a monitor in the route table: open, repeat, still-down or close its key.
// fields: { monitor, state: "down" or "up", incident (id or null), since (time), test }.
// T3's builtin checks feed the same function, with sender "builtin" and the relay's incident id.
// A test event (test: true) never opens, repeats or closes a real key: it gets a key of its own,
// closed at once, so a test notice can't hide a real outage.
function uptimeEvent(state, fields, sender, row, nowMs) {
  const base = {
    received_at: iso(nowMs), test: fields.test, sender, monitor: fields.monitor,
    factory: row.factory, severity: row.severity, incident: fields.incident, since: fields.since,
  };
  if (fields.test) {
    const id = uniqueKeyId(state, `${fields.monitor}:${fields.incident || fields.since}`);
    const now = iso(nowMs);
    const key = {
      id, monitor: fields.monitor, factory: row.factory, severity: row.severity, incident: fields.incident,
      opened_at: now, closed_at: now, closed_by: "test", last_still_down_at: null, events: [], test: true,
      fires: [],
    };
    state.keys.push(key);
    store(state, key, { id: nextId(state, nowMs), kind: fields.state, ...base, outage: id });
    return "test";
  }
  const open = openKey(state, fields.monitor);
  if (fields.state === "up") {
    if (!open) return "dropped";
    open.closed_at = iso(nowMs);
    open.closed_by = "up";
    store(state, open, { id: nextId(state, nowMs), kind: "up", ...base, outage: open.id });
    return "closed";
  }
  if (open) {
    const last = Date.parse(open.last_still_down_at || open.opened_at);
    if (nowMs - last < STILL_DOWN_MS) return "dropped";
    open.last_still_down_at = iso(nowMs);
    store(state, open, { id: nextId(state, nowMs), kind: "still-down", ...base, outage: open.id });
    return "still-down";
  }
  const id = uniqueKeyId(state, `${fields.monitor}:${fields.incident || fields.since}`);
  const key = {
    id, monitor: fields.monitor, factory: row.factory, severity: row.severity, incident: fields.incident,
    opened_at: iso(nowMs), closed_at: null, closed_by: null, last_still_down_at: null, events: [],
    test: fields.test, fires: [],
  };
  state.keys.push(key);
  store(state, key, { id: nextId(state, nowMs), kind: "down", ...base, outage: id });
  return "opened";
}

// The alert sender. Each new key and each still-down repeat (and the weekly test alert) fires the
// alert task once, through config.fire, with fixed fields only. The relay counts its own fires in
// the last 10 minutes against limits.at_once (triage.at_once, 1 when unset) and limits.fire_limit
// (the platform's limit for the task, none when unset). Over either, the fire is refused: it is
// recorded on the key, the key stays open, and the next still-down repeat tries again.
// planFire only decides and records; the call itself runs after the state is written (sendFires).
function firesInWindow(state, nowMs) {
  let n = 0;
  for (const k of state.keys) {
    for (const f of k.fires || []) {
      if (f.result !== "refused" && nowMs - Date.parse(f.at) < FIRE_WINDOW_MS) n += 1;
    }
  }
  return n;
}

function fireLimit(config) {
  const limits = config.limits || {};
  const atOnce = Number.isInteger(limits.at_once) && limits.at_once >= 1 ? limits.at_once : 1;
  const task = Number.isInteger(limits.fire_limit) && limits.fire_limit >= 1 ? limits.fire_limit : null;
  return task !== null && task < atOnce ? { max: task, reason: "fire_limit" } : { max: atOnce, reason: "at_once" };
}

// An open real key that hasn't alerted since its last refusal or failed call (or never fired).
function waitingKey(k) {
  if (k.closed_at !== null || k.test) return false;
  const fires = k.fires || [];
  return fires.length === 0 || fires[fires.length - 1].result !== "sent";
}

// When the key's alert last went out, in ms; -Infinity if it never did.
function lastSent(k) {
  const sent = (k.fires || []).filter((f) => f.result === "sent");
  return sent.length ? Date.parse(sent[sent.length - 1].at) : -Infinity;
}

function planFire(state, key, nowMs, config) {
  if (typeof config.fire !== "function") return null;
  const event = state.events[state.events.length - 1];
  const at = iso(nowMs);
  key.fires = key.fires || [];
  const { max, reason } = fireLimit(config);
  // The order of the free places: each other open real key that is waiting (no fire yet, or its
  // latest refused or failed) and whose alert last went out earlier, or never, keeps one place ahead
  // of this one. So a second outage never waits as long as the first lasts, and outages take turns.
  // The weekly test alert comes after every waiting real key, so it never takes a real outage's place.
  const mine = key.test === true ? Infinity : lastSent(key);
  const ahead = state.keys.filter((k) => k.id !== key.id && waitingKey(k) && lastSent(k) < mine).length;
  if (firesInWindow(state, nowMs) + ahead >= max) {
    const refused = { event: event.id, at, result: "refused", reason };
    key.fires.push(refused);
    return { ...refused, fields: null };
  }
  key.fires.push({ event: event.id, at, result: "sent", reason: null });
  const fields = {
    key: key.id, event: event.id, kind: event.kind, factory: key.factory, monitor: key.monitor,
    severity: key.severity, incident: key.incident, since: event.since,
    repeat: state.events.filter((e) => e.outage === key.id && e.kind === "still-down").length,
    test: key.test === true, fired_at: at,
  };
  if (event.kind === "deploy") {
    // A deploy fires like an alert, through the incidents path, with its final state and no monitor.
    fields.monitor = null;
    fields.since = null;
    fields.state = event.state;
  }
  return { event: event.id, at, result: "sent", reason: null, fields };
}

// An uptime event, then its fire. Returns { result, fire } (fire null when nothing fires).
function uptimeAndFire(state, fields, sender, row, nowMs, config) {
  const result = uptimeEvent(state, fields, sender, row, nowMs);
  if (!FIRED.includes(result)) return { result, fire: null };
  const event = state.events[state.events.length - 1];
  const key = state.keys.find((k) => k.id === event.outage);
  return { result, fire: planFire(state, key, nowMs, config) };
}

// Call the alert task for each planned fire, then mark a call that failed on its key.
async function sendFires(store, fires, config) {
  const failed = [];
  for (const f of fires) {
    if (!f || f.result !== "sent") continue;
    let ok = false;
    try {
      const answer = await config.fire(f.fields);
      ok = !(answer && answer.ok === false);
    } catch (e) {
      ok = false; // no answer counts as a failed call; the next still-down repeat tries again
    }
    if (!ok) failed.push(f.event);
  }
  if (failed.length) {
    await commit(store, (state) => {
      const next = JSON.parse(JSON.stringify(state));
      for (const k of next.keys) {
        for (const f of k.fires || []) if (failed.includes(f.event) && f.result === "sent") f.result = "failed";
      }
      return { result: null, state: next };
    });
  }
  return failed;
}

function deployEvent(state, fields, sender, row, nowMs) {
  if (fields.environment !== "production" || !FINAL_DEPLOY.includes(fields.state)) return "dropped";
  if (state.keys.some((k) => k.id === fields.deploy)) return "dropped";
  const now = iso(nowMs);
  // A deploy's key holds the one event and is closed at once: it never waits for anything.
  // A deploy is never urgent: an urgent row's deploys are kept and fired as normal.
  const key = {
    id: fields.deploy, factory: row.factory, severity: row.severity === "urgent" ? "normal" : row.severity,
    incident: null, opened_at: now, closed_at: now, closed_by: null, last_still_down_at: null, events: [],
    test: fields.test,
  };
  state.keys.push(key);
  store(state, key, {
    id: nextId(state, nowMs), kind: "deploy", received_at: now, test: fields.test, sender,
    factory: row.factory, severity: row.severity, deploy: fields.deploy, state: fields.state,
    environment: "production", outage: fields.deploy,
  });
  return "stored";
}

// Only the fixed fields of the sender's kind; null if one isn't an id, an enum, a time or a boolean.
function fixedFields(kind, raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const test = raw.test === undefined ? false : raw.test;
  if (typeof test !== "boolean") return null;
  // Each id and enum must be a string before its pattern: a pattern test would read ["d1"] as "d1".
  const str = (v) => typeof v === "string";
  if (kind === "uptime") {
    const incident = raw.incident === undefined ? null : raw.incident;
    if (!str(raw.monitor) || !NAME.test(raw.monitor) || !str(raw.state) || !["down", "up"].includes(raw.state)) return null;
    if (incident !== null && (!str(incident) || !REF.test(incident))) return null;
    if (typeof raw.since !== "string" || !TIME.test(raw.since)) return null;
    return { monitor: raw.monitor, state: raw.state, incident, since: raw.since, test };
  }
  if (!str(raw.deploy) || !REF.test(raw.deploy) || !str(raw.state) || !NAME.test(raw.state)) return null;
  if (!str(raw.environment) || !NAME.test(raw.environment)) return null;
  return { deploy: raw.deploy, state: raw.state, environment: raw.environment, test };
}

function inbound(request, state, nowMs, config, name) {
  const table = config.table || {};
  const sender = (table.senders || []).find((s) => s.name === name);
  // The same refusal for an unknown sender and a wrong secret, so neither can be probed.
  if (!sender || !sameSecret(presented(request), secretValue(config, sender.secret))) {
    return reply(401, { ok: false, error: "refused" });
  }
  let raw;
  try {
    raw = JSON.parse(request.body || "");
  } catch (e) {
    return reply(400, { ok: false, error: "bad-body" });
  }
  const fields = fixedFields(sender.kind, raw);
  if (!fields) return reply(400, { ok: false, error: "bad-fields" });
  const rows = (table.monitors || []).filter((m) => m.sender === sender.name);
  let row;
  if (sender.kind === "uptime") {
    row = rows.find((m) => m.monitor === fields.monitor);
    if (!row) return reply(404, { ok: false, error: "unknown-monitor" });
  } else {
    // A deploy names no monitor: its factory is the one the sender's rows map to.
    const factories = [...new Set(rows.map((m) => m.factory))];
    if (factories.length !== 1) return reply(422, { ok: false, error: "no-single-factory" });
    row = rows[0];
  }
  let result;
  let fire = null;
  if (sender.kind !== "uptime") {
    result = deployEvent(state, fields, sender.name, row, nowMs);
    if (result === "stored") fire = planFire(state, state.keys[state.keys.length - 1], nowMs, config);
  } else {
    ({ result, fire } = uptimeAndFire(state, fields, sender.name, row, nowMs, config));
  }
  const response = fire && fire.result === "refused"
    ? reply(429, { ok: false, error: "fire-refused", result, kept: true })
    : reply(200, { ok: true, result });
  response.fires = fire ? [fire] : [];
  return response;
}

function agentRoute(request, state, nowMs, config, route) {
  const routes = (config.table || {}).routes || {};
  const entry = routes[route];
  if (!entry || !sameSecret(presented(request), secretValue(config, entry.token))) {
    return reply(401, { ok: false, error: "refused" });
  }
  if (HOST_ROUTES.includes(route)) return reply(501, { ok: false, error: "not built" }); // no host backend
  if (route === "health") {
    const open = state.keys.filter((k) => k.closed_at === null).length;
    return reply(200, { ok: true, version: VERSION, store: "ok", keys: { open, closed: state.keys.length - open } });
  }
  if (route === "keys") {
    const onlyOpen = /(^|[?&])open=(1|true)(&|$)/.test(request.path.split("?")[1] || "");
    const keys = state.keys.filter((k) => !onlyOpen || k.closed_at === null);
    const ids = new Set(keys.map((k) => k.id));
    return reply(200, { ok: true, keys, events: state.events.filter((e) => ids.has(e.outage)) });
  }
  return reply(200, { ok: true, checks: uptimeStates(state, config, request.path) });
}

// Each monitor's check state: a builtin monitor's from its checks, a sender's from its keys.
// ?monitor=NAME gives that one only (the adapter's check_state).
function uptimeStates(state, config, path) {
  const m = /(^|[?&])monitor=([a-z0-9-]+)(&|$)/.exec(String(path).split("?")[1] || "");
  const builtin = new Set(builtinMonitors(config.table).map((row) => row.monitor));
  const deploySenders = new Set(((config.table || {}).senders || []).filter((x) => x.kind === "deploy").map((x) => x.name));
  const out = [];
  for (const row of ((config.table || {}).monitors || [])) {
    if (m && row.monitor !== m[2]) continue;
    if (deploySenders.has(row.sender)) continue; // a deploy sender's row maps deploys, not a check
    const open = openKey(state, row.monitor);
    let entry;
    if (builtin.has(row.monitor)) {
      const c = (state.checks || {})[row.monitor] || { state: "unknown", since: null, checked_at: null };
      entry = { monitor: row.monitor, by: "relay", state: c.state, since: c.since, checked_at: c.checked_at };
    } else {
      const ups = state.events.filter((e) => e.monitor === row.monitor && e.kind === "up" && !e.test);
      const since = open ? state.events.find((e) => e.outage === open.id).since : (ups.length ? ups[ups.length - 1].since : null);
      entry = { monitor: row.monitor, by: "service", state: open ? "down" : (ups.length ? "up" : "unknown"), since,
        checked_at: null };
    }
    out.push({ ...entry, key: open ? open.id : null });
  }
  return out;
}

// ---------------------------------------------------------------- the host routes (S15)
//
// The core calls the host backend (config.host, SHIM.md, "The host") with one call per operation:
// deployStatus, listDeploys, preview, rollback, promote and readLogs, plus `capabilities`, the host
// adapter's declared capabilities. Agents never hold the host's token: only the relay calls the host.
//
//   GET  /status?deploy=ID  or  ?target=NAME    one deploy's state, or the target's live deploy
//   GET  /deploys?target=NAME[&since=TIME]      the target's deploys, newest first, and its live one
//   GET  /logs?deploy=ID[&since=TIME]           the deploy's log lines, passed on as data, never stored
//   POST /rollback  { target, to, incident, effect, test }
//   POST /promote   { target, deploy, effect, test }
//
// A change (rollback or promote) needs an effect key, `effect`: the id of the effect's intent in
// the ledger, so no change runs without one. The relay keys a rollback by the incident key and the
// target deploy (`rollback:<incident>:<to>`) and a promote by the target and the deploy
// (`promote:<target>:<deploy>`), and passes that key to the host. It refuses a repeated key or a
// repeated effect key (409 repeated), a test (422 test-key: a test key, or a test alert's incident
// key, never changes anything), a second change on the target while one runs when the host has
// one_change_at_a_time (409 busy), and a rollback past rollback_depth (422 depth). A rollback's
// incident must be an open uptime key the relay holds (409 closed-key, 422 not-an-incident), so a
// target that has recovered is never rolled back on its old key. The relay records each change (ids, enums and times only)
// in its state before calling the host, so two requests close together can't both pass as the first.

function hostAnswer(err) {
  const kind = err && typeof err.kind === "string" && Object.hasOwn(HOST_ERRORS, err.kind) ? err.kind : null;
  if (!kind) return reply(502, { ok: false, error: "host-failed" });
  return reply(HOST_ERRORS[kind], { ok: false, error: `host-${kind}` });
}

function queryOf(path) {
  return new URLSearchParams(String(path || "").split("?")[1] || "");
}

function capabilitiesOf(config) {
  const caps = (config.host && config.host.capabilities) || {};
  return {
    rollback_depth: Number.isInteger(caps.rollback_depth) && caps.rollback_depth >= 0 ? caps.rollback_depth : 0,
    one_change_at_a_time: caps.one_change_at_a_time !== false,
  };
}

// A read route: the query's ids and times are checked, then the host's answer is passed on.
async function hostRead(route, request, config) {
  const q = queryOf(request.path);
  const since = q.get("since");
  if (since !== null && !TIME.test(since)) return reply(400, { ok: false, error: "bad-fields" });
  const deploy = q.get("deploy");
  const target = q.get("target");
  if (deploy !== null && !REF.test(deploy)) return reply(400, { ok: false, error: "bad-fields" });
  if (target !== null && !NAME.test(target)) return reply(400, { ok: false, error: "bad-fields" });
  const h = config.host;
  try {
    if (route === "status") {
      if (deploy !== null) return reply(200, { ok: true, ...(await h.deployStatus({ deploy })) });
      if (target === null) return reply(400, { ok: false, error: "bad-fields" });
      const listed = await h.listDeploys({ target });
      if (!listed.live) return reply(200, { ok: true, target, live: null, status: null });
      return reply(200, { ok: true, target, live: listed.live, status: await h.deployStatus({ deploy: listed.live }) });
    }
    if (route === "deploys") {
      if (target === null) return reply(400, { ok: false, error: "bad-fields" });
      return reply(200, { ok: true, ...(await h.listDeploys({ target, since: since || undefined })) });
    }
    if (deploy === null) return reply(400, { ok: false, error: "bad-fields" });
    // Log lines are outside text: passed on as data for the caller to treat as data (P11), never kept.
    return reply(200, { ok: true, ...(await h.readLogs({ deploy, since: since || undefined })) });
  } catch (e) {
    return hostAnswer(e);
  }
}

// A change's fixed fields, or null if one isn't an id, a name or a boolean.
function changeFields(route, raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const str = (v) => typeof v === "string";
  const test = raw.test === undefined ? false : raw.test;
  if (typeof test !== "boolean") return null;
  if (!str(raw.target) || !NAME.test(raw.target)) return null;
  if (raw.effect !== undefined && (!str(raw.effect) || !REF.test(raw.effect))) return null;
  const effect = raw.effect === undefined ? null : raw.effect;
  if (route === "rollback") {
    if (!str(raw.to) || !REF.test(raw.to) || !str(raw.incident) || !REF.test(raw.incident)) return null;
    return { target: raw.target, to: raw.to, incident: raw.incident, effect, test,
      key: `rollback:${raw.incident}:${raw.to}` };
  }
  if (!str(raw.deploy) || !REF.test(raw.deploy)) return null;
  return { target: raw.target, to: raw.deploy, incident: null, effect, test, key: `promote:${raw.target}:${raw.deploy}` };
}

// Bring the relay's unfinished changes on the target up to date from the host's own list of
// changes, which the host keeps by key (called only when the list was read without error). A
// running change the host has done is done. A pending one (the relay stopped between recording it
// and recording the host's answer) takes the host's state when the host has it; when the host
// doesn't have it after PENDING_GRACE_MS it is failed and its key free for a new try. A host that
// lists no changes can't say: the pending change becomes "unknown" after PENDING_GRACE_MS, its key
// held, and the caller is told, so the lead asks the owner to check the target. Even a new try of
// a freed key can't run the change twice: the host treats a repeated key as the same change.
function refreshChanges(changes, target, listed, nowMs) {
  const lists = Array.isArray(listed && listed.changes);
  const byKey = new Map((lists ? listed.changes : []).map((c) => [c.key, c]));
  for (const c of changes) {
    if (c.target !== target || !LIVE_CHANGE.includes(c.state)) continue;
    const got = byKey.get(c.key);
    if (got && got.state === "done") {
      c.state = "done";
      c.done_at = c.done_at || iso(nowMs);
      if (typeof got.live === "string" && REF.test(got.live)) c.live = got.live;
    } else if (got && c.state === "pending") {
      c.state = "running";
    } else if (!got && c.state === "pending" && nowMs - Date.parse(c.at) >= PENDING_GRACE_MS) {
      c.state = lists ? "failed" : "unknown";
      c.error = lists ? "no-answer" : "outcome-unknown";
    }
  }
}

// The checks a change must pass against the state and the host's list; null when it may go ahead.
function refuseChange(route, f, state, listed, caps) {
  const changes = state.changes || [];
  // A change still pending on the target, after the refresh, has an outcome nobody knows yet.
  const stuck = changes.find((c) => c.target === f.target && c.state === "pending");
  if (stuck) return reply(409, { ok: false, error: "outcome-unknown", key: stuck.key, state: "pending" });
  const unknown = changes.find((c) => c.state === "unknown" && (c.key === f.key || c.effect === f.effect));
  if (unknown) return reply(409, { ok: false, error: "outcome-unknown", key: unknown.key, state: "unknown" });
  const kept = (c) => c.state !== "failed"; // a change the host refused never happened: its key is free
  if (changes.some((c) => kept(c) && (c.key === f.key || c.effect === f.effect))) {
    return reply(409, { ok: false, error: "repeated", key: f.key });
  }
  if (route === "rollback") {
    const incident = state.keys.find((k) => k.id === f.incident);
    if (incident && incident.test) return reply(422, { ok: false, error: "test-key" });
    if (!incident) return reply(404, { ok: false, error: "unknown-key" });
    if (!incident.monitor) return reply(422, { ok: false, error: "not-an-incident" }); // a deploy's key
    if (incident.closed_at !== null) return reply(409, { ok: false, error: "closed-key" });
  }
  if (caps.one_change_at_a_time && changes.some((c) => c.target === f.target && LIVE_CHANGE.includes(c.state))) {
    return reply(409, { ok: false, error: "busy" });
  }
  if (route === "rollback") {
    // Only earlier production deploys that succeeded, counted back from the live one.
    const list = (listed && listed.deploys) || [];
    const at = list.findIndex((d) => d.deploy === listed.live);
    if (at < 0) return reply(409, { ok: false, error: "nothing-live" });
    const back = list.slice(at + 1).filter((d) => d.production && d.state === "success");
    const n = back.findIndex((d) => d.deploy === f.to);
    if (n < 0) return reply(404, { ok: false, error: "not-earlier" });
    if (n + 1 > caps.rollback_depth) return reply(422, { ok: false, error: "depth", depth: caps.rollback_depth });
  }
  return null;
}

async function hostChange(route, request, store, clock, config) {
  let raw;
  try {
    raw = JSON.parse(request.body || "");
  } catch (e) {
    return reply(400, { ok: false, error: "bad-body" });
  }
  const f = changeFields(route, raw);
  if (!f) return reply(400, { ok: false, error: "bad-fields" });
  if (f.effect === null) return reply(422, { ok: false, error: "no-effect-key" });
  if (f.test) return reply(422, { ok: false, error: "test-key" });
  const caps = capabilitiesOf(config);
  let listed = null;
  let listError = null;
  try {
    listed = await config.host.listDeploys({ target: f.target }); // read before the state, like the probe
  } catch (e) {
    listError = e;
  }
  const nowMs = clock();
  // Reserve the change: written before the host is called, so a second request sees it.
  const reserved = await commit(store, (state) => {
    const next = JSON.parse(JSON.stringify(state));
    expire(next, nowMs); // a key past its 24 hours is closed before it is checked
    next.changes = next.changes || [];
    if (listError) {
      // No list: a pending change stays pending, and nothing new starts.
      const stuck = next.changes.find((c) => c.target === f.target && c.state === "pending");
      const refused = stuck ? reply(409, { ok: false, error: "outcome-unknown", key: stuck.key, state: "pending" })
        : hostAnswer(listError);
      return { result: refused, state };
    }
    refreshChanges(next.changes, f.target, listed, nowMs);
    const refused = refuseChange(route, f, next, listed, caps);
    // A refusal keeps what the refresh settled, and adds nothing.
    if (refused) return { result: refused, state: next };
    next.seq += 1; // the change's own number, so its answer finds this record and no other
    const change = { n: next.seq, key: f.key, kind: route, target: f.target, effect: f.effect, incident: f.incident,
      from: listed.live || null, to: f.to, state: "pending", at: iso(nowMs), done_at: null, error: null };
    next.changes.push(change);
    return { result: { change }, state: next };
  });
  if (!reserved) return reply(503, { ok: false, error: "busy" });
  if (!reserved.change) return reserved;
  let answer;
  let failure = null;
  try {
    answer = route === "rollback"
      ? await config.host.rollback({ target: f.target, to: f.to, key: f.key })
      : await config.host.promote({ deploy: f.to, key: f.key });
  } catch (e) {
    failure = hostAnswer(e);
  }
  const doneMs = clock();
  const state = failure ? "failed" : (answer && answer.state === "running" ? "running" : "done");
  await commit(store, (current) => {
    const next = JSON.parse(JSON.stringify(current));
    // Its own record, by number: pending, or settled by another request in the meantime.
    const c = (next.changes || []).find((x) => x.n === reserved.change.n);
    if (!c) return { result: null, state: current };
    c.state = state;
    c.done_at = state === "done" ? iso(doneMs) : null;
    c.error = failure ? failure.body.error : null;
    if (answer && typeof answer.live === "string" && REF.test(answer.live)) c.live = answer.live;
    return { result: null, state: next };
  });
  if (failure) return failure;
  return reply(200, { ok: true, key: f.key, effect: f.effect, kind: route, target: f.target, state,
    from: reserved.change.from, live: answer && answer.live ? answer.live : null });
}

// Finished changes go 7 days after they finished, like closed keys; running ones stay.
function expireChanges(state, nowMs) {
  if (!state.changes) return false;
  const before = state.changes.length;
  state.changes = state.changes.filter((c) => LIVE_CHANGE.includes(c.state) ||
    Date.parse(c.done_at || c.at) + KEEP_CLOSED_MS > nowMs);
  return state.changes.length !== before;
}

async function hostRoute(route, request, store, clock, config) {
  const entry = ((config.table || {}).routes || {})[route];
  if (!entry || !sameSecret(presented(request), secretValue(config, entry.token))) {
    return reply(401, { ok: false, error: "refused" });
  }
  const method = String(request.method || "GET").toUpperCase();
  if (method !== (HOST_CHANGES.includes(route) ? "POST" : "GET")) return reply(405, { ok: false, error: "wrong-method" });
  if (HOST_READS.includes(route)) return hostRead(route, request, config);
  return hostChange(route, request, store, clock, config);
}

// One request against the state. Returns the response and the new state (a copy; the input is untouched).
function step(request, state, nowMs, config) {
  const next = JSON.parse(JSON.stringify(state || emptyState()));
  expire(next, nowMs);
  const path = String(request.path || "/").split("?")[0];
  const parts = path.split("/").filter(Boolean);
  const method = String(request.method || "GET").toUpperCase();
  let response;
  if (parts.length === 2 && parts[0] === "events" && method === "POST") {
    response = inbound(request, next, nowMs, config, parts[1]);
  } else if (parts.length === 1 && HOST_ROUTES.includes(parts[0])) {
    // Only without a host: with one, handle runs these before step (they call the host).
    response = agentRoute(request, next, nowMs, config, parts[0]);
  } else if (parts.length === 1 && BUILT.includes(parts[0]) && method === "GET") {
    response = agentRoute(request, next, nowMs, config, parts[0]);
  } else {
    response = reply(404, { ok: false, error: "no-such-route" });
  }
  const fires = response.fires || [];
  delete response.fires;
  return { response, state: next, fires };
}

// Read the state, run fn on it, and write it back only if no other request wrote in between.
async function commit(store, fn) {
  for (let i = 0; i < CAS_TRIES; i++) {
    const got = await store.get(STATE_KEY);
    const before = got ? got.value : null;
    const { result, state } = fn(before || emptyState());
    if (JSON.stringify(state) === JSON.stringify(before || emptyState())) return result;
    if (await store.cas(STATE_KEY, got ? got.version : null, state)) return result;
  }
  return null;
}

async function handle(request, store, clock, config) {
  const parts = String(request.path || "/").split("?")[0].split("/").filter(Boolean);
  if (config.host && parts.length === 1 && HOST_ROUTES.includes(parts[0])) {
    return hostRoute(parts[0], request, store, clock, config);
  }
  const nowMs = clock();
  const out = await commit(store, (state) => {
    const { response, state: next, fires } = step(request, state, nowMs, config);
    // A refused or bad request stores nothing, not even the expiry it ran; an alert whose fire was
    // refused is kept, so its key stays open for the next repeat.
    const keep = response.status === 200 || fires.length > 0;
    return { result: { response, fires: keep ? fires : [] }, state: keep ? next : state };
  });
  if (!out) return reply(503, { ok: false, error: "busy" });
  // The call runs after the state is written, so a slow alert task never holds a write. A failed call
  // is an error answer to the outside caller, which may send again; the key and the event are kept.
  const failed = await sendFires(store, out.fires, config);
  if (failed.length && out.response.status === 200) {
    return reply(502, { ok: false, error: "fire-failed", result: out.response.body.result, kept: true });
  }
  return out.response;
}

// The timer: "5m" runs the builtin checks, closes keys past 24 hours and drops old ones; "weekly"
// also stores one test alert per factory in the route table, marked test: true, like any alert.
async function tick(schedule, store, clock, config) {
  // The builtin checks' requests run before the state is read, so a slow target never holds a write.
  const results = schedule === "5m" && typeof config.probe === "function" && builtinMonitors(config.table).length
    ? await probeAll(config.table, config.probe, clock) : [];
  const nowMs = clock();
  const out = await commit(store, (state) => {
    const next = JSON.parse(JSON.stringify(state));
    expire(next, nowMs);
    const rows = new Map(((config.table || {}).monitors || []).map((row) => [row.monitor, row]));
    const fires = [];
    for (const fields of applyResults(next, results)) {
      fires.push(uptimeAndFire(next, fields, "builtin", rows.get(fields.monitor), nowMs, config).fire);
    }
    if (schedule === "weekly") {
      const seen = new Set();
      for (const row of ((config.table || {}).monitors || [])) {
        if (seen.has(row.factory)) continue;
        seen.add(row.factory);
        fires.push(uptimeAndFire(next, { monitor: "relay-test", state: "down", incident: null, since: iso(nowMs), test: true },
          "builtin", { factory: row.factory, severity: "low" }, nowMs, config).fire);
      }
    }
    return { result: { changed: JSON.stringify(next) !== JSON.stringify(state), fires: fires.filter(Boolean) }, state: next };
  });
  if (!out) return { changed: false, error: "busy" };
  // Builtin checks have no outside caller to answer: a refused or failed fire is only recorded on the key.
  if (typeof config.fire !== "function") return { changed: out.changed };
  const failed = await sendFires(store, out.fires, config);
  return { changed: out.changed, fired: out.fires.filter((f) => f.result === "sent" && !failed.includes(f.event)).length,
    refused: out.fires.filter((f) => f.result === "refused").length, failed: failed.length };
}

export { VERSION, STATE_KEY, step, handle, tick, uptimeEvent, sameSecret, emptyState, FIRE_WINDOW_MS, HOST_ROUTES };
