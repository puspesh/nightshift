// The relay's own uptime checks: the builtin uptime adapter (docs/adapters.md, "uptime").
//
// On its 5-minute timer the relay requests each builtin monitor's target from the route table (a
// monitor with a `check` and no `sender`) and compares the answer with `check.expect_status`. An
// answer slower than `check.timeout_ms`, another status, or no answer is a failure. Two failures in
// a row turn the monitor down, and two passes in a row turn it up again; each turn is fed to the
// core's key logic as an uptime event from sender "builtin", like an inbound alert.
//
//   probeAll(table, probe, clock) -> [{ monitor, ok, at }]      requests every builtin target
//   applyResults(state, results) -> [uptime fields]             pure: counts, returns the events
//
// probe(url, timeoutMs) comes from the platform shim (relay/SHIM.md): it resolves to
// { status, ms } or rejects. It is the only outside call, and the checks never read the answer's body.

const PASSES_TO_UP = 2;
const FAILS_TO_DOWN = 2;

function iso(ms) {
  return new Date(ms).toISOString().replace(/\.[0-9]{3}Z$/, "Z");
}

function builtinMonitors(table) {
  return ((table || {}).monitors || []).filter((m) => m.check && !m.sender);
}

async function probeAll(table, probe, clock) {
  return Promise.all(builtinMonitors(table).map(async (m) => {
    const start = clock();
    let ok = false;
    try {
      const answer = await probe(m.target, m.check.timeout_ms);
      const ms = answer && Number.isFinite(answer.ms) ? answer.ms : clock() - start;
      ok = !!answer && answer.status === m.check.expect_status && ms <= m.check.timeout_ms;
    } catch (e) {
      ok = false; // no answer, a refused connection or a timeout: a failure
    }
    return { monitor: m.monitor, ok, at: clock() };
  }));
}

// state.checks[monitor] = { state: "unknown" | "up" | "down", since, fails, passes, failing_since,
// passing_since, incident, checked_at }. Returns the uptime events to feed the key logic: a down when
// a monitor turns down, a down repeat for each failure while it stays down (the key logic keeps one
// still-down every 5 minutes), and an up when it turns up.
function applyResults(state, results) {
  state.checks = state.checks || {};
  const events = [];
  for (const r of results) {
    const c = state.checks[r.monitor] || { state: "unknown", since: null, fails: 0, passes: 0, failing_since: null,
      passing_since: null, incident: null, checked_at: null };
    c.checked_at = iso(r.at);
    if (r.ok) {
      c.fails = 0;
      c.failing_since = null;
      c.passes += 1;
      if (c.passes === 1) c.passing_since = c.checked_at;
      if (c.state !== "up" && c.passes >= PASSES_TO_UP) {
        const wasDown = c.state === "down";
        c.state = "up";
        c.since = c.passing_since;
        if (wasDown) events.push({ monitor: r.monitor, state: "up", incident: c.incident, since: c.since, test: false });
        c.incident = null;
      }
    } else {
      c.passes = 0;
      c.passing_since = null;
      c.fails += 1;
      if (c.fails === 1) c.failing_since = c.checked_at;
      if (c.state === "down") {
        events.push({ monitor: r.monitor, state: "down", incident: c.incident, since: c.since, test: false });
      } else if (c.fails >= FAILS_TO_DOWN) {
        c.state = "down";
        c.since = c.failing_since;
        // The relay's own incident id: one per outage, from when the first failed check ran.
        c.incident = `relay-${c.failing_since.replace(/[-:]/g, "")}`;
        events.push({ monitor: r.monitor, state: "down", incident: c.incident, since: c.since, test: false });
      }
    }
    state.checks[r.monitor] = c;
  }
  return events;
}

export { builtinMonitors, probeAll, applyResults, PASSES_TO_UP, FAILS_TO_DOWN };
