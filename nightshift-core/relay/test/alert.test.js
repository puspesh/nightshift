// incidents T1: the alert sender in the relay core (plan incidents v1, acceptance check 1).
// Run from tests/relay/test_relay_alert.py. Every name, secret and address here is made up.

import test from "node:test";
import assert from "node:assert/strict";
import * as core from "../core.js";

const SECRETS = { HEALTH_TOKEN: "made-up-health-token", KEYS_TOKEN: "made-up-keys-token",
  UPTIME_TOKEN: "made-up-uptime-token", WATCHER_SECRET: "made-up-watcher-secret", HOST_SECRET: "made-up-host-secret" };
const TABLE = {
  routes: { health: { token: "${HEALTH_TOKEN}" }, keys: { token: "${KEYS_TOKEN}" }, uptime: { token: "${UPTIME_TOKEN}" } },
  senders: [
    { name: "example-watcher", kind: "uptime", secret: "${WATCHER_SECRET}" },
    { name: "example-host", kind: "deploy", secret: "${HOST_SECRET}" },
  ],
  monitors: [
    { monitor: "example-site-home", factory: "example-site", severity: "urgent", target: "https://example.com/",
      sender: "example-watcher" },
    { monitor: "example-site-api", factory: "example-site", severity: "normal", target: "https://example.com/api",
      sender: "example-watcher" },
    { monitor: "example-site-deploys", factory: "example-site", severity: "normal", target: "https://example.com/",
      sender: "example-host" },
    { monitor: "example-app-home", factory: "example-app", severity: "urgent", target: "https://example.org/",
      check: { expect_status: 200, timeout_ms: 1000 } },
  ],
};
const T0 = Date.parse("2026-12-31T02:00:00Z");
const MIN = 60 * 1000;
const FIELDS = ["event", "factory", "fired_at", "incident", "key", "kind", "monitor", "repeat", "severity", "since", "test"];
const ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const TIME = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/;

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

// A relay whose alert task records each fire; `answer` sets how it answers: "ok", "fail" (rejects)
// or "no" (resolves { ok: false }). The probe answers `probe` for the builtin monitor.
function relay(limits = {}, opts = {}) {
  let now = T0;
  let answer = "ok";
  let probe = { status: 200, ms: 40 };
  const fired = [];
  const store = memoryStore();
  const config = {
    table: TABLE, secret: (n) => SECRETS[n], limits,
    probe: async () => { if (probe === "none") throw new Error("no answer"); return probe; },
  };
  if (!opts.noFire) {
    config.fire = async (fields) => {
      if (answer === "fail") throw new Error("not started");
      if (answer === "no") return { ok: false };
      fired.push(fields);
      return { ok: true };
    };
  }
  const clock = () => now;
  return {
    fired, store, config,
    at(ms) { now = ms; },
    answer(a) { answer = a; },
    probe(p) { probe = p; },
    post(body, sender = "example-watcher", secret = SECRETS.WATCHER_SECRET) {
      return core.handle({ method: "POST", path: `/events/${sender}`, headers: { authorization: `Bearer ${secret}` },
        body: JSON.stringify(body) }, store, clock, config);
    },
    tick(schedule) { return core.tick(schedule, store, clock, config); },
    state() { const got = store.data.get(core.STATE_KEY); return got ? got.value : core.emptyState(); },
    key(monitor) { return this.state().keys.find((k) => k.monitor === monitor && !k.test); },
  };
}

const down = (monitor = "example-site-home", extra = {}) => ({ monitor, state: "down", incident: "inc-1",
  since: "2026-12-31T01:59:00Z", ...extra });

function onlyFixed(fields) {
  assert.deepEqual(Object.keys(fields).sort(), FIELDS);
  for (const name of ["key", "event", "factory", "monitor"]) assert.match(fields[name], ID, name);
  assert.ok(fields.incident === null || ID.test(fields.incident));
  assert.ok(["down", "still-down"].includes(fields.kind));
  assert.ok(["urgent", "normal", "low"].includes(fields.severity));
  assert.match(fields.since, TIME);
  assert.match(fields.fired_at, TIME);
  assert.ok(Number.isInteger(fields.repeat) && fields.repeat >= 0);
  assert.equal(typeof fields.test, "boolean");
}

test("a new key fires once, with fixed fields only", async () => {
  const r = relay();
  const out = await r.post(down("example-site-home", { note: "free text the sender added", summary: "site down!" }));
  assert.deepEqual(out, { status: 200, body: { ok: true, result: "opened" } });
  assert.equal(r.fired.length, 1);
  onlyFixed(r.fired[0]);
  const homeId = "example-site-home:inc-1";
  assert.deepEqual(r.fired[0], {
    key: homeId, event: r.key("example-site-home").events[0], kind: "down",
    factory: "example-site", monitor: "example-site-home", severity: "urgent", incident: "inc-1",
    since: "2026-12-31T01:59:00Z", repeat: 0, test: false, fired_at: "2026-12-31T02:00:00Z",
  });
  assert.ok(!JSON.stringify(r.fired).includes("free text") && !JSON.stringify(r.state()).includes("free text"));
  assert.deepEqual(r.key("example-site-home").fires,
    [{ event: r.fired[0].event, at: "2026-12-31T02:00:00Z", result: "sent", reason: null }]);
});

test("a repeat inside 5 minutes doesn't fire; a still-down repeat fires once", async () => {
  const r = relay({ at_once: 5 });
  await r.post(down());
  r.at(T0 + 4 * MIN);
  assert.equal((await r.post(down())).body.result, "dropped");
  assert.equal(r.fired.length, 1);
  r.at(T0 + 5 * MIN);
  assert.equal((await r.post(down())).body.result, "still-down");
  r.at(T0 + 6 * MIN);
  assert.equal((await r.post(down())).body.result, "dropped");
  assert.equal(r.fired.length, 2);
  onlyFixed(r.fired[1]);
  assert.equal(r.fired[1].kind, "still-down");
  assert.equal(r.fired[1].repeat, 1);
  assert.equal(r.fired[1].key, r.fired[0].key);
  assert.notEqual(r.fired[1].event, r.fired[0].event);
});

test("recovered fires nothing; a kept deploy fires once, never urgent", async () => {
  const r = relay({ at_once: 5 });
  await r.post(down());
  await r.post({ ...down(), state: "up" });
  assert.equal(r.fired.length, 1);
  assert.equal(r.fired[0].kind, "down");
  // Host T2: a kept production deploy fires triage like an alert. host.test.js has the rest.
  await r.post({ deploy: "dpl-1", state: "failure", environment: "production" }, "example-host", SECRETS.HOST_SECRET);
  assert.equal(r.fired.length, 2);
  assert.equal(r.fired[1].kind, "deploy");
  assert.equal(r.fired[1].severity, "normal");
  assert.equal(r.fired[1].state, "failure");
});

test("over triage.at_once the fire is refused: the key stays open, the caller gets an error, the next repeat fires", async () => {
  const r = relay({ at_once: 1 });
  await r.post(down("example-site-home"));
  r.at(T0 + 9 * MIN);
  const refused = await r.post(down("example-site-api", { incident: "inc-2" }));
  assert.deepEqual(refused, { status: 429, body: { ok: false, error: "fire-refused", result: "opened", kept: true } });
  const key = r.key("example-site-api");
  assert.equal(key.closed_at, null); // kept and open
  assert.deepEqual(key.fires, [{ event: key.events[0], at: "2026-12-31T02:09:00Z", result: "refused", reason: "at_once" }]);
  assert.equal(r.fired.length, 1);
  // A sender that sends again at once is a repeat inside 5 minutes: dropped, not fired.
  assert.equal((await r.post(down("example-site-api", { incident: "inc-2" }))).body.result, "dropped");
  // The next still-down repeat comes after the first fire left the 10-minute window, and fires.
  r.at(T0 + 14 * MIN);
  const again = await r.post(down("example-site-api", { incident: "inc-2" }));
  assert.deepEqual(again, { status: 200, body: { ok: true, result: "still-down" } });
  assert.equal(r.fired.length, 2);
  assert.equal(r.fired[1].key, "example-site-api:inc-2");
  assert.equal(r.fired[1].kind, "still-down");
  assert.deepEqual(r.key("example-site-api").fires.map((f) => f.result), ["refused", "sent"]);
});

test("at_once unset counts as 1, and a refused fire isn't counted as a call", async () => {
  const r = relay();
  await r.post(down("example-site-home"));
  r.at(T0 + 1 * MIN);
  assert.equal((await r.post(down("example-site-api", { incident: "inc-2" }))).status, 429);
  r.at(T0 + 10 * MIN);
  // The home key's fire left the window; the api key's refusal never counted, so one call is free.
  assert.equal((await r.post(down("example-site-api", { incident: "inc-2" }))).status, 200);
  assert.equal(r.fired.length, 2);
});

test("over the fire limit the fire is refused the same way", async () => {
  const r = relay({ at_once: 5, fire_limit: 1 });
  await r.post(down("example-site-home"));
  r.at(T0 + 1 * MIN);
  const refused = await r.post(down("example-site-api", { incident: "inc-2" }));
  assert.equal(refused.status, 429);
  assert.equal(refused.body.error, "fire-refused");
  assert.equal(r.key("example-site-api").fires[0].reason, "fire_limit");
  assert.equal(r.key("example-site-api").closed_at, null);
  r.at(T0 + 11 * MIN);
  assert.equal((await r.post(down("example-site-api", { incident: "inc-2" }))).status, 200);
  assert.equal(r.fired.length, 2);
});

test("a failed call is an error answer and is marked failed on the key; the next repeat tries again", async () => {
  for (const how of ["fail", "no"]) {
    const r = relay({ at_once: 5 });
    r.answer(how);
    const out = await r.post(down());
    assert.deepEqual(out, { status: 502, body: { ok: false, error: "fire-failed", result: "opened", kept: true } });
    const key = r.key("example-site-home");
    assert.equal(key.closed_at, null);
    assert.deepEqual(key.fires.map((f) => [f.result, f.reason]), [["failed", null]]);
    r.answer("ok");
    r.at(T0 + 5 * MIN);
    assert.equal((await r.post(down())).status, 200);
    assert.equal(r.fired.length, 1);
    assert.deepEqual(r.key("example-site-home").fires.map((f) => f.result), ["failed", "sent"]);
  }
});

test("builtin checks fire with no caller to answer; a refusal is only recorded", async () => {
  const r = relay({ at_once: 1 });
  r.at(T0 + 1 * MIN);
  await r.post(down("example-site-home")); // uses the one call of the window, until 02:11
  r.probe({ status: 503, ms: 40 });
  r.at(T0 + 5 * MIN);
  await r.tick("5m");
  r.at(T0 + 10 * MIN);
  const opened = await r.tick("5m"); // second fail: the key opens, and its fire is refused
  assert.deepEqual(opened, { changed: true, fired: 0, refused: 1, failed: 0 });
  const key = r.key("example-app-home");
  assert.equal(key.closed_at, null);
  assert.equal(key.fires[0].result, "refused");
  r.at(T0 + 15 * MIN);
  const repeat = await r.tick("5m"); // still down: the next repeat fires
  assert.deepEqual(repeat, { changed: true, fired: 1, refused: 0, failed: 0 });
  assert.equal(r.fired.length, 2);
  onlyFixed(r.fired[1]);
  assert.deepEqual([r.fired[1].monitor, r.fired[1].kind, r.fired[1].factory, r.fired[1].severity],
    ["example-app-home", "still-down", "example-app", "urgent"]);
  assert.match(r.fired[1].incident, /^relay-/);
});

test("the weekly test alert fires with test true", async () => {
  const r = relay({ at_once: 5 });
  const out = await r.tick("weekly");
  assert.equal(out.fired, 2); // one per factory in the route table
  for (const f of r.fired) {
    onlyFixed(f);
    assert.equal(f.test, true);
    assert.equal(f.kind, "down");
    assert.equal(f.monitor, "relay-test");
    assert.equal(f.severity, "low");
  }
  assert.deepEqual(r.fired.map((f) => f.factory).sort(), ["example-app", "example-site"]);
  // Its key is closed at once, like any test alert's, and holds the fire.
  const tests = r.state().keys.filter((k) => k.test);
  assert.ok(tests.every((k) => k.closed_by === "test" && k.fires.length === 1 && k.fires[0].result === "sent"));
});

test("with no fire function nothing fires and nothing is recorded", async () => {
  const r = relay({}, { noFire: true });
  assert.deepEqual(await r.post(down()), { status: 200, body: { ok: true, result: "opened" } });
  assert.deepEqual(r.key("example-site-home").fires, []);
  assert.deepEqual(await r.tick("weekly"), { changed: true });
});

test("step plans the fire but never calls it, and stays pure", () => {
  let calls = 0;
  const config = { table: TABLE, secret: (n) => SECRETS[n], fire: () => { calls += 1; }, limits: { at_once: 1 } };
  const state = core.emptyState();
  const before = JSON.stringify(state);
  const req = { method: "POST", path: "/events/example-watcher",
    headers: { authorization: `Bearer ${SECRETS.WATCHER_SECRET}` }, body: JSON.stringify(down()) };
  const a = core.step(req, state, T0, config);
  const b = core.step(req, state, T0, config);
  assert.equal(calls, 0);
  assert.equal(JSON.stringify(state), before);
  assert.deepEqual(a, b);
  assert.equal(a.fires.length, 1);
  assert.equal(a.fires[0].result, "sent");
});

// Round 1 fix: a waiting key gets the next free place before a repeat of a key that already alerted.
test("two outages at once each get their alert within the next window", async () => {
  const table = { ...TABLE, monitors: [...TABLE.monitors,
    { monitor: "example-app-api", factory: "example-app", severity: "normal", target: "https://example.org/api",
      check: { expect_status: 200, timeout_ms: 1000 } }] };
  const r = relay(); // at_once unset: 1
  r.config.table = table;
  r.probe({ status: 503, ms: 40 });
  const firedAt = { "example-app-home": [], "example-app-api": [] };
  for (let m = 5; m <= 70; m += 5) {
    r.at(T0 + m * MIN);
    const before = r.fired.length;
    await r.tick("5m");
    for (const f of r.fired.slice(before)) firedAt[f.monitor].push(m);
  }
  // Both keys opened at 10 minutes; one fires then, the other in the next window, and they take turns.
  assert.deepEqual(firedAt["example-app-home"], [10, 30, 50, 70]);
  assert.deepEqual(firedAt["example-app-api"], [20, 40, 60]);
  for (const k of r.state().keys) assert.equal(k.closed_at, null);
});

test("with at_once 3 and four outages, the fourth fires in the next window", async () => {
  const r = relay({ at_once: 3 });
  const monitors = ["m-1", "m-2", "m-3", "m-4"];
  r.config.table = { ...TABLE, senders: TABLE.senders, monitors: monitors.map((m) => (
    { monitor: m, factory: "example-site", severity: "urgent", target: "https://example.com/", sender: "example-watcher" })) };
  for (const m of monitors) await r.post(down(m, { incident: `inc-${m}` }));
  assert.deepEqual(r.fired.map((f) => f.monitor), ["m-1", "m-2", "m-3"]);
  // Repeats every 5 minutes, in order. Once the window frees, one of its 3 places is kept for m-4,
  // which fires in that window although its repeat comes last; m-3 waits for the one after.
  for (const t of [5, 10]) {
    r.at(T0 + t * MIN);
    for (const m of monitors) await r.post(down(m, { incident: `inc-${m}` }));
  }
  assert.deepEqual(r.fired.slice(3).map((f) => [f.monitor, f.kind, f.fired_at]), [
    ["m-1", "still-down", "2026-12-31T02:10:00Z"], ["m-2", "still-down", "2026-12-31T02:10:00Z"],
    ["m-4", "still-down", "2026-12-31T02:10:00Z"]]);
  r.at(T0 + 20 * MIN);
  for (const m of monitors) await r.post(down(m, { incident: `inc-${m}` }));
  // m-3, refused last window, has a place kept in this one; m-4 comes after the window fills, and waits.
  assert.deepEqual(r.fired.slice(6).map((f) => f.monitor), ["m-1", "m-2", "m-3"]);
});

test("the weekly test alert goes after a waiting real key", async () => {
  const r = relay({ at_once: 1 });
  r.at(T0 + 1 * MIN);
  await r.post(down("example-site-home"));
  r.at(T0 + 2 * MIN);
  assert.equal((await r.post(down("example-site-api", { incident: "inc-2" }))).status, 429); // api waits
  r.at(T0 + 12 * MIN); // the window is free again, and the api key is still waiting
  const out = await r.tick("weekly");
  assert.deepEqual([out.fired, out.refused], [0, 2]);
  assert.ok(r.state().keys.filter((k) => k.test).every((k) => k.fires[0].result === "refused"));
  assert.equal((await r.post(down("example-site-api", { incident: "inc-2" }))).status, 200); // its repeat fires
  assert.equal(r.fired.at(-1).monitor, "example-site-api");
});

test("a key gives way only when the free places are needed by keys waiting ahead of it", async () => {
  const r = relay({ at_once: 5 });
  r.answer("fail");
  await r.post(down("example-site-api", { incident: "inc-2" })); // a failed call: the api key waits
  r.answer("ok");
  await r.post(down("example-site-home")); // free places left: the home key fires
  r.at(T0 + 5 * MIN);
  await r.post(down("example-site-home")); // 2 calls in the window, 1 waiting ahead: still a place
  assert.deepEqual(r.fired.map((f) => [f.monitor, f.kind]), [["example-site-home", "down"], ["example-site-home", "still-down"]]);
});

