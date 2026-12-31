// The fake host: an in-memory host for tests only (plan host v1, T1; docs/adapters.md, "host").
//
// It keeps deploys per target, a live pointer, a check result per deploy and log lines with a
// retention, and it does nothing outside: no network, no files, no timers. The time comes from the
// clock it is given (milliseconds since the epoch), as in the relay core.
//
//   const host = createFakeHost({ capabilities, switches, clock })
//
// The six operations of the host role, each async, each answering raw fields (ids, states, times):
//
//   deployStatus({ deploy })                  -> { deploy, target, state, commit, author, at, production, live, check }
//   listDeploys({ target, since })            -> { target, live, deploys: [...] }, newest first
//   preview({ branch })                       -> { branch, url }
//   rollback({ target, to, key })             -> { target, live, from, key, state, repeat }
//   promote({ deploy, key })                  -> { target, live, from, key, state, repeat }
//   readLogs({ deploy, since })               -> { deploy, lines: [{ at, text }] }  (text is data, P11)
//
// A refusal throws a HostError with a `kind`: "not_found", "refused", "depth", "busy", "held" or
// "down". A repeated key never makes a second change: it answers the first change with repeat: true,
// so an effect's search finds it by key.
//
// The test side, which a real host does by itself:
//
//   host.deploy({ target, commit, author, docs_only, production, state, check, logs }) -> deploy id
//   host.setCheck(deploy, "pass" | "fail")      a check result for a deploy
//   host.finishChange()                          ends a running change (switch slow_changes)
//   host.set(switches)                           changes switches mid-test
//   host.deployEvent(deploy or { deploy })       the deploy event the host would send
//
// Capabilities (as the manifest's, each one a setting a test can flip):
//   rollback_depth (0 = no rollback), hold_after_rollback, one_change_at_a_time,
//   deploys_commit_authors ("any" | "owner", with switches.owner the owner's author name),
//   skips_docs_only, log_retention (a duration such as "1h" or "30d").
// Switches: failing_check (new deploys fail their check), refuse_rollback, slow_changes (a
//   rollback or promote stays running until finishChange), down (every call fails as down), owner.

import { pathToFileURL } from "node:url";

const STATES = ["building", "success", "failure", "error", "skipped"];
const FINAL = ["success", "failure", "error"];

const DEFAULT_CAPABILITIES = {
  rollback_depth: 1,
  hold_after_rollback: false,
  one_change_at_a_time: true,
  deploy_events: "self",
  log_retention: "1h",
  deploys_commit_authors: "any",
  skips_docs_only: false,
  preview_sign_in: "none",
  token_scope: "project",
  reached_via: "relay",
};

const DEFAULT_SWITCHES = {
  failing_check: false,
  refuse_rollback: false,
  slow_changes: false,
  down: false,
  owner: "example-owner",
};

class HostError extends Error {
  constructor(kind, message) {
    super(message);
    this.kind = kind;
  }
}

function durationMs(text) {
  const m = /^([0-9]+)([smhd])$/.exec(String(text || ""));
  if (!m) throw new HostError("refused", `log_retention ${JSON.stringify(text)} is not a duration`);
  return Number(m[1]) * { s: 1000, m: 60000, h: 3600000, d: 86400000 }[m[2]];
}

function iso(ms) {
  return new Date(ms).toISOString().replace(/\.[0-9]{3}Z$/, "Z");
}

function createFakeHost(options = {}) {
  const caps = { ...DEFAULT_CAPABILITIES, ...(options.capabilities || {}) };
  const sw = { ...DEFAULT_SWITCHES, ...(options.switches || {}) };
  const clock = options.clock || (() => 0);
  const deploys = new Map(); // id -> deploy
  const live = new Map(); // target -> live deploy id
  const held = new Set(); // targets where a rollback holds new deploys until a promote
  const changes = new Map(); // key -> change
  let running = null; // the change still running (switch slow_changes)
  let n = 0;

  function gate() {
    if (sw.down) throw new HostError("down", "the host is down");
  }

  function get(id) {
    const d = deploys.get(id);
    if (!d) throw new HostError("not_found", `no deploy ${id}`);
    return d;
  }

  function view(d) {
    return {
      deploy: d.id, target: d.target, state: d.state, commit: d.commit, author: d.author, at: iso(d.at),
      production: d.production, live: live.get(d.target) === d.id, check: d.check, reason: d.reason,
    };
  }

  // Deploys that could be live: production deploys that succeeded, newest first.
  function liveable(target) {
    return [...deploys.values()].filter((d) => d.target === target && d.production && d.state === "success")
      .sort((a, b) => b.at - a.at || b.seq - a.seq);
  }

  function startChange(kind, target, from, to, key) {
    if (caps.one_change_at_a_time && running) {
      throw new HostError("busy", `a ${running.kind} on ${running.target} is still running`);
    }
    const change = { kind, target, from, to, key, at: iso(clock()), state: sw.slow_changes ? "running" : "done" };
    changes.set(key, change);
    live.set(target, to);
    if (sw.slow_changes) running = change;
    return change;
  }

  function answer(change, repeat) {
    return { target: change.target, live: change.to, from: change.from, key: change.key, state: change.state,
             kind: change.kind, repeat };
  }

  function repeated(key, kind) {
    const c = changes.get(key);
    if (!c) return null;
    if (c.kind !== kind) throw new HostError("refused", `key ${key} was used for a ${c.kind}`);
    return answer(c, true);
  }

  const host = {
    capabilities: caps,

    async deployStatus({ deploy } = {}) {
      gate();
      return view(get(deploy));
    },

    async listDeploys({ target, since } = {}) {
      gate();
      const after = since ? Date.parse(since) : -Infinity;
      const list = [...deploys.values()].filter((d) => d.target === target && d.at >= after)
        .sort((a, b) => b.at - a.at || b.seq - a.seq).map(view);
      const keyed = [...changes.values()].filter((c) => c.target === target);
      return { target, live: live.get(target) || null, deploys: list, changes: keyed.map((c) => answer(c, false)) };
    },

    async preview({ branch } = {}) {
      gate();
      if (!branch) throw new HostError("refused", "a preview needs a branch");
      return { branch, url: `https://preview.fake-host.invalid/${encodeURIComponent(branch)}` };
    },

    async rollback({ target, to, key } = {}) {
      gate();
      if (!key) throw new HostError("refused", "a rollback needs a key");
      const again = repeated(key, "rollback");
      if (again) return again;
      if (sw.refuse_rollback) throw new HostError("refused", "the host refused the rollback");
      const from = live.get(target);
      if (!from) throw new HostError("not_found", `nothing is live on ${target}`);
      const current = get(from);
      const back = liveable(target).filter((d) => d.seq < current.seq); // only deploys older than the live one
      const at = back.findIndex((d) => d.id === to);
      if (at < 0) throw new HostError("not_found", `${to} is not an earlier production deploy of ${target}`);
      if (at + 1 > caps.rollback_depth) {
        throw new HostError("depth", `${to} is ${at + 1} deploys back; this host rolls back at most ${caps.rollback_depth}`);
      }
      const change = startChange("rollback", target, from, to, key);
      if (caps.hold_after_rollback) held.add(target);
      return answer(change, false);
    },

    async promote({ deploy, key } = {}) {
      gate();
      if (!key) throw new HostError("refused", "a promote needs a key");
      const again = repeated(key, "promote");
      if (again) return again;
      const d = get(deploy);
      if (!d.production || d.state !== "success") {
        throw new HostError("refused", `${deploy} is not a production deploy that succeeded`);
      }
      const change = startChange("promote", d.target, live.get(d.target) || null, d.id, key);
      held.delete(d.target);
      return answer(change, false);
    },

    async readLogs({ deploy, since } = {}) {
      gate();
      const d = get(deploy);
      const keep = clock() - durationMs(caps.log_retention);
      const after = since ? Date.parse(since) : -Infinity;
      return { deploy, lines: d.logs.filter((l) => l.at >= keep && l.at >= after).map((l) => ({ at: iso(l.at), text: l.text })) };
    },

    // ---------------------------------------------------------------- the test side

    deploy({ target, commit, author = sw.owner, docs_only = false, production = true, state = "success",
             check, logs = [] } = {}) {
      if (!target || !commit) throw new HostError("refused", "a deploy needs a target and a commit");
      if (!STATES.includes(state)) throw new HostError("refused", `state must be one of ${STATES.join(", ")}`);
      n += 1;
      const id = `dpl-${String(n).padStart(4, "0")}`;
      const d = { id, seq: n, target, commit, author, production, state, at: clock(), reason: null,
                  check: check || (sw.failing_check ? "fail" : "pass"),
                  logs: logs.map((text) => ({ at: clock(), text: String(text) })) };
      if (caps.deploys_commit_authors === "owner" && author !== sw.owner) {
        d.state = "skipped";
        d.reason = "author";
      } else if (caps.skips_docs_only && docs_only) {
        d.state = "skipped";
        d.reason = "docs_only";
      }
      deploys.set(id, d);
      if (d.production && d.state === "success") {
        if (held.has(target)) d.reason = "held"; // built, but nothing goes live until a promote
        else live.set(target, id);
      }
      return id;
    },

    setCheck(deploy, result) {
      if (!["pass", "fail"].includes(result)) throw new HostError("refused", "a check is pass or fail");
      get(deploy).check = result;
    },

    log(deploy, text) {
      get(deploy).logs.push({ at: clock(), text: String(text) });
    },

    finishChange() {
      if (running) running.state = "done";
      running = null;
    },

    set(switches) {
      Object.assign(sw, switches);
    },

    held(target) {
      return held.has(target);
    },

    deployEvent(which) {
      const d = get(typeof which === "object" && which ? which.deploy : which);
      return { deploy: d.id, target: d.target, state: d.state, production: d.production, commit: d.commit,
               at: iso(d.at), final: FINAL.includes(d.state) };
    },
  };
  return host;
}

// Run as a script, for the Python tests: read { capabilities, switches, steps } from stdin, where a
// step is { op, args } (an operation or a test-side call) or { op: "advance", ms } (ms may also sit in
// args), and print one
// answer per step: { ok: value } or { error: { kind, message } }.
async function runScript(text) {
  const script = JSON.parse(text || "{}");
  let now = Date.parse(script.start || "2026-12-31T10:00:00Z");
  const host = createFakeHost({ capabilities: script.capabilities, switches: script.switches, clock: () => now });
  const out = [];
  for (const step of script.steps || []) {
    try {
      if (step.op === "advance") {
        now += Number(step.ms ?? (step.args || {}).ms) || 0;
        out.push({ ok: iso(now) });
      } else if (step.op === "setCheck") {
        out.push({ ok: host.setCheck(step.args.deploy, step.args.result) ?? null });
      } else if (step.op === "log") {
        out.push({ ok: host.log(step.args.deploy, step.args.text) ?? null });
      } else if (step.op === "held") {
        out.push({ ok: host.held(step.args.target) });
      } else if (step.op === "capabilities") {
        out.push({ ok: host.capabilities });
      } else if (typeof host[step.op] === "function") {
        out.push({ ok: (await host[step.op](step.args || {})) ?? null });
      } else {
        out.push({ error: { kind: "refused", message: `no operation ${step.op}` } });
      }
    } catch (e) {
      if (!(e instanceof HostError)) throw e;
      out.push({ error: { kind: e.kind, message: e.message } });
    }
  }
  return out;
}

const isMain = typeof process !== "undefined" && process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href;
if (isMain) {
  let text = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (c) => { text += c; });
  process.stdin.on("end", async () => {
    process.stdout.write(JSON.stringify(await runScript(text)) + "\n");
  });
}

export { createFakeHost, runScript, HostError, DEFAULT_CAPABILITIES, DEFAULT_SWITCHES, FINAL };
