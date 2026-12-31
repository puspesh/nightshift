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
//             probe(url, timeoutMs) -> { status, ms }, the builtin checks' one outside request }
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
const RESERVED = ["status", "deploys", "logs", "rollback", "promote"];
const STILL_DOWN_MS = 5 * 60 * 1000;
const KEY_OPEN_MS = 24 * 60 * 60 * 1000;
const KEEP_CLOSED_MS = 7 * 24 * 60 * 60 * 1000;
const FINAL_DEPLOY = ["success", "failure", "error"];
const REF = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const NAME = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const TIME = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$/;
const SECRET_REF = /^\$\{([A-Z][A-Z0-9_]{2,63})\}$/;
const CAS_TRIES = 8;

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
  return changed;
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
    test: fields.test,
  };
  state.keys.push(key);
  store(state, key, { id: nextId(state, nowMs), kind: "down", ...base, outage: id });
  return "opened";
}

function deployEvent(state, fields, sender, row, nowMs) {
  if (fields.environment !== "production" || !FINAL_DEPLOY.includes(fields.state)) return "dropped";
  if (state.keys.some((k) => k.id === fields.deploy)) return "dropped";
  const now = iso(nowMs);
  // A deploy's key holds the one event and is closed at once: it never waits for anything.
  const key = {
    id: fields.deploy, factory: row.factory, severity: row.severity, incident: null, opened_at: now,
    closed_at: now, closed_by: null, last_still_down_at: null, events: [], test: fields.test,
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
  const result = sender.kind === "uptime"
    ? uptimeEvent(state, fields, sender.name, row, nowMs)
    : deployEvent(state, fields, sender.name, row, nowMs);
  return reply(200, { ok: true, result });
}

function agentRoute(request, state, nowMs, config, route) {
  const routes = (config.table || {}).routes || {};
  const entry = routes[route];
  if (!entry || !sameSecret(presented(request), secretValue(config, entry.token))) {
    return reply(401, { ok: false, error: "refused" });
  }
  if (RESERVED.includes(route)) return reply(501, { ok: false, error: "not built" });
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
  } else if (parts.length === 1 && (BUILT.includes(parts[0]) || RESERVED.includes(parts[0])) && method === "GET") {
    response = agentRoute(request, next, nowMs, config, parts[0]);
  } else {
    response = reply(404, { ok: false, error: "no-such-route" });
  }
  return { response, state: next };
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
  const nowMs = clock();
  const out = await commit(store, (state) => {
    const { response, state: next } = step(request, state, nowMs, config);
    // A refused or bad request stores nothing, not even the expiry it ran.
    return { result: response, state: response.status === 200 ? next : state };
  });
  return out || reply(503, { ok: false, error: "busy" });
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
    for (const fields of applyResults(next, results)) {
      uptimeEvent(next, fields, "builtin", rows.get(fields.monitor), nowMs);
    }
    if (schedule === "weekly") {
      const seen = new Set();
      for (const row of ((config.table || {}).monitors || [])) {
        if (seen.has(row.factory)) continue;
        seen.add(row.factory);
        uptimeEvent(next, { monitor: "relay-test", state: "down", incident: null, since: iso(nowMs), test: true },
          "builtin", { factory: row.factory, severity: "low" }, nowMs);
      }
    }
    return { result: { changed: JSON.stringify(next) !== JSON.stringify(state) }, state: next };
  });
  return out || { changed: false, error: "busy" };
}

export { VERSION, STATE_KEY, step, handle, tick, uptimeEvent, sameSecret, emptyState };
