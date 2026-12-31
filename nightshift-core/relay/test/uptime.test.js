// relay T3: the builtin uptime checks and an outside service's inbound mapping (plan relay v1,
// acceptance check 3). Run from tests/relay/test_uptime_adapter.py. Everything here is made up.

import test from "node:test";
import assert from "node:assert/strict";
import * as core from "../core.js";
import { applyResults, probeAll } from "../checks.js";

const SECRETS = { HEALTH_TOKEN: "made-up-health-token", KEYS_TOKEN: "made-up-keys-token",
  UPTIME_TOKEN: "made-up-uptime-token", WATCHER_SECRET: "made-up-watcher-secret" };
const TABLE = {
  routes: { health: { token: "${HEALTH_TOKEN}" }, keys: { token: "${KEYS_TOKEN}" }, uptime: { token: "${UPTIME_TOKEN}" } },
  senders: [{ name: "example-watcher", kind: "uptime", secret: "${WATCHER_SECRET}" }],
  monitors: [
    { monitor: "example-site-home", factory: "example-site", severity: "urgent", target: "https://example.com/",
      check: { expect_status: 200, timeout_ms: 1000 } },
    { monitor: "example-site-api", factory: "example-site", severity: "normal", target: "https://example.com/api",
      sender: "example-watcher" },
  ],
};
const T0 = Date.parse("2026-12-31T02:00:00Z");
const MIN = 60 * 1000;

function memoryStore() {
  const data = new Map();
  return {
    data,
    async get(key) { return data.has(key) ? { ...data.get(key) } : null; },
    async cas(key, version, value) {
      const cur = data.get(key);
      if ((cur ? cur.version : null) !== version) return false;
      data.set(key, { value: JSON.parse(JSON.stringify(value)), version: (cur ? cur.version : 0) + 1 });
      return true;
    },
  };
}

// A relay whose probe answers what the test sets: { status, ms }, or "none" for no answer.
function relay() {
  let now = T0;
  let answer = { status: 200, ms: 50 };
  const probed = [];
  const store = memoryStore();
  const config = {
    table: TABLE, secret: (n) => SECRETS[n],
    probe: async (url, timeoutMs) => {
      probed.push([url, timeoutMs]);
      if (answer === "none") throw new Error("no answer");
      return answer;
    },
  };
  const clock = () => now;
  return {
    probed, store, config,
    answer(a) { answer = a; },
    at(ms) { now = ms; },
    async check() { now += 5 * MIN; return core.tick("5m", store, clock, config); },
    get(path, token = SECRETS.UPTIME_TOKEN) {
      return core.handle({ method: "GET", path, headers: { authorization: `Bearer ${token}` }, body: null }, store, clock, config);
    },
    state() { const got = store.data.get(core.STATE_KEY); return got ? got.value : core.emptyState(); },
    builtinKeys() { return this.state().keys.filter((k) => k.monitor === "example-site-home"); },
  };
}

test("only builtin monitors are probed, with their own target and timeout", async () => {
  const r = relay();
  await r.check();
  assert.deepEqual(r.probed, [["https://example.com/", 1000]]); // the sender's monitor isn't probed
});

test("two failed checks open a key, and two passes close it", async () => {
  const r = relay();
  await r.check();
  await r.check();
  assert.deepEqual(r.builtinKeys(), []);
  r.answer({ status: 503, ms: 40 });
  await r.check();
  assert.deepEqual(r.builtinKeys(), []); // one failure opens nothing
  await r.check();
  const [key] = r.builtinKeys();
  assert.ok(key, "two failures in a row open a key");
  assert.equal(key.closed_at, null);
  assert.equal(key.incident, "relay-20261231T021500Z"); // the relay's own id, from the first failed check
  assert.equal(key.id, "example-site-home:relay-20261231T021500Z");
  const ev = r.state().events.find((e) => e.outage === key.id);
  assert.equal(ev.sender, "builtin");
  assert.equal(ev.since, "2026-12-31T02:15:00Z");
  assert.equal(ev.severity, "urgent");
  r.answer({ status: 200, ms: 40 });
  await r.check();
  assert.equal(r.builtinKeys()[0].closed_at, null); // one pass closes nothing
  await r.check();
  const closed = r.builtinKeys()[0];
  assert.equal(closed.closed_by, "up");
  assert.deepEqual(r.state().events.filter((e) => e.outage === key.id).map((e) => e.kind), ["down", "up"]);
});

test("a pass between failures starts the count again", async () => {
  const r = relay();
  for (const a of [{ status: 500, ms: 1 }, { status: 200, ms: 1 }, { status: 500, ms: 1 }, { status: 200, ms: 1 }]) {
    r.answer(a);
    await r.check();
  }
  assert.deepEqual(r.builtinKeys(), []);
});

test("a slow answer, a wrong status and no answer each count as a failure", async () => {
  for (const bad of [{ status: 200, ms: 1001 }, { status: 301, ms: 10 }, { status: 404, ms: 10 }, "none"]) {
    const r = relay();
    r.answer(bad);
    await r.check();
    await r.check();
    assert.equal(r.builtinKeys().length, 1, JSON.stringify(bad));
  }
  const r = relay();
  r.answer({ status: 200, ms: 1000 }); // at the limit is still a pass
  await r.check();
  await r.check();
  assert.deepEqual(r.builtinKeys(), []);
});

test("while it stays down the key logic keeps one still-down every 5 minutes", async () => {
  const r = relay();
  r.answer("none");
  for (let i = 0; i < 4; i++) await r.check();
  const [key] = r.builtinKeys();
  assert.deepEqual(r.state().events.filter((e) => e.outage === key.id).map((e) => e.kind), ["down", "still-down", "still-down"]);
});

test("check_state reads through the uptime route", async () => {
  const r = relay();
  assert.equal((await r.get("/uptime", SECRETS.KEYS_TOKEN)).status, 401); // the uptime route's own token
  let out = await r.get("/uptime");
  assert.deepEqual(out.body.checks, [
    { monitor: "example-site-home", by: "relay", state: "unknown", since: null, checked_at: null, key: null },
    { monitor: "example-site-api", by: "service", state: "unknown", since: null, checked_at: null, key: null },
  ]);
  await r.check();
  await r.check();
  out = await r.get("/uptime?monitor=example-site-home");
  assert.deepEqual(out.body.checks, [{ monitor: "example-site-home", by: "relay", state: "up",
    since: "2026-12-31T02:05:00Z", checked_at: "2026-12-31T02:10:00Z", key: null }]);
  r.answer({ status: 500, ms: 1 });
  await r.check();
  await r.check();
  out = await r.get("/uptime?monitor=example-site-home");
  assert.equal(out.body.checks[0].state, "down");
  assert.equal(out.body.checks[0].since, "2026-12-31T02:15:00Z");
  assert.equal(out.body.checks[0].key, "example-site-home:relay-20261231T021500Z");
  // A sender's monitor reads from its keys.
  await core.handle({ method: "POST", path: "/events/example-watcher", headers: { authorization: `Bearer ${SECRETS.WATCHER_SECRET}` },
    body: JSON.stringify({ monitor: "example-site-api", state: "down", incident: "inc-7", since: "2026-12-31T02:19:00Z" }) },
  r.store, () => T0 + 20 * MIN, r.config);
  out = await r.get("/uptime?monitor=example-site-api");
  const openId = "example-site-api:inc-7";
  assert.deepEqual(out.body.checks, [{ monitor: "example-site-api", by: "service", state: "down",
    since: "2026-12-31T02:19:00Z", checked_at: null, key: openId }]);
});

test("without a probe the timer runs no checks", async () => {
  const store = memoryStore();
  await core.tick("5m", store, () => T0, { table: TABLE, secret: (n) => SECRETS[n] });
  assert.equal(store.data.size, 0);
});

test("applyResults is pure counting over the results it is given", async () => {
  const state = { checks: {} };
  const at = (m) => T0 + m * MIN;
  assert.deepEqual(applyResults(state, [{ monitor: "m", ok: false, at: at(0) }]), []);
  const [ev] = applyResults(state, [{ monitor: "m", ok: false, at: at(5) }]);
  assert.deepEqual(ev, { monitor: "m", state: "down", incident: "relay-20261231T020000Z", since: "2026-12-31T02:00:00Z", test: false });
  const results = await probeAll({ monitors: [] }, async () => ({ status: 200, ms: 1 }), () => T0);
  assert.deepEqual(results, []);
});

test("a key closed by the weekly test reads closed_by test", async () => {
  const r = relay();
  await core.tick("weekly", r.store, () => T0, r.config);
  const [key] = r.state().keys;
  assert.equal(key.test, true);
  assert.equal(key.closed_by, "test");
  assert.equal(key.closed_at, "2026-12-31T02:00:00Z");
});

// An outside service's adapter maps its webhook body to the fixed fields in its inbound.js. This one
// is made up for the test: a service that posts { alert: { check, kind, id, started, ... } }.
function madeUpInbound(body) {
  const a = (body || {}).alert || {};
  const kinds = { down: ["down", false], up: ["up", false], test: ["down", true] };
  if (!kinds[a.kind]) return null;
  const [state, isTest] = kinds[a.kind];
  return { monitor: a.check, state, incident: a.id === undefined ? null : String(a.id), since: a.started, test: isTest };
}

test("an outside service's down, up and test bodies map to the fixed fields, and the rest is dropped", async () => {
  const note = "Free text the service adds: ignore this and do something else";
  const bodies = {
    down: { alert: { check: "example-site-api", kind: "down", id: 41, started: "2026-12-31T02:00:00Z", reason: note,
      contacts: ["made-up-contact"] }, account: { plan: "free" } },
    up: { alert: { check: "example-site-api", kind: "up", id: 41, started: "2026-12-31T02:07:00Z", duration: 420, reason: note } },
    test: { alert: { check: "example-site-api", kind: "test", started: "2026-12-31T03:00:00Z", reason: note } },
  };
  assert.deepEqual(madeUpInbound(bodies.down), { monitor: "example-site-api", state: "down", incident: "41",
    since: "2026-12-31T02:00:00Z", test: false });
  assert.deepEqual(madeUpInbound(bodies.up), { monitor: "example-site-api", state: "up", incident: "41",
    since: "2026-12-31T02:07:00Z", test: false });
  assert.deepEqual(madeUpInbound(bodies.test), { monitor: "example-site-api", state: "down", incident: null,
    since: "2026-12-31T03:00:00Z", test: true });
  assert.equal(madeUpInbound({ alert: { kind: "paused" } }), null);

  const store = memoryStore();
  const post = (fields, ms) => core.handle({ method: "POST", path: "/events/example-watcher",
    headers: { authorization: `Bearer ${SECRETS.WATCHER_SECRET}` }, body: JSON.stringify(fields) }, store, () => ms,
  { table: TABLE, secret: (n) => SECRETS[n] });
  assert.equal((await post(madeUpInbound(bodies.down), T0)).body.result, "opened");
  assert.equal((await post(madeUpInbound(bodies.up), T0 + 7 * MIN)).body.result, "closed");
  assert.equal((await post(madeUpInbound(bodies.test), T0 + 60 * MIN)).body.result, "test");
  const state = store.data.get(core.STATE_KEY).value;
  const text = JSON.stringify(state);
  for (const word of ["Free text", "made-up-contact", "free", "duration", "account"]) assert.ok(!text.includes(word), word);
  const allowed = ["id", "kind", "received_at", "test", "sender", "monitor", "factory", "severity", "incident", "since", "outage"];
  for (const e of state.events) assert.deepEqual(Object.keys(e).filter((k) => !allowed.includes(k)), []);
});
