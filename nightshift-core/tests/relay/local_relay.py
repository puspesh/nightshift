"""The local relay: relay/core.js served over localhost through node, for tests only.

It is the only shim in plan relay v1 (relay/SHIM.md says what a shim gives). It keeps the state in
memory, in one node process, so a read always sees the last write and compare-and-set holds; the
clock is the test's, so nothing waits. T3, T4, T5 and the incidents plan build on it. The API:

    with LocalRelay(table, secrets, now="2026-12-31T02:00:00Z") as relay:
        relay.url                                   # http://127.0.0.1:<port>
        relay.get("keys", token="...")              # -> (status, body dict)
        relay.post("example-watcher", {...}, secret="...")   # an inbound event, -> (status, body)
        relay.request("GET", "/health", token=...)  # any path
        relay.set_time("2026-12-31T02:05:00Z")      # the relay's clock
        relay.tick("5m")                            # or "weekly": what the platform's timer does
        relay.fires()                               # every fire the alert sender made, oldest first
        relay.set_fire("fail")                      # the next fires fail ("ok" again to undo)

``targets`` gives the local relay the shim's probe (relay/SHIM.md, "A probe"): it maps each builtin
monitor's made-up target in the table to a local address the test serves, and ``probe(url, timeout_ms)``
requests that address and resolves to ``{ status, ms }``, or rejects on a timeout, no answer, or a
target the map doesn't name (it never requests an outside address). Without ``targets`` there is no
probe, so no builtin check runs.

``at_once`` and ``fire_limit`` are the alert sender's limits (relay/SHIM.md, "A fire"). Fires are kept
in memory, in the node process, as the fixed fields the core sent; nothing is started.

``host`` gives the local relay the shim's host (relay/SHIM.md, "The host"): the fake host from
adapters/host/fake/, made with ``{"capabilities": ..., "switches": ...}`` and the relay's own clock, so
the host routes run against it. ``relay.fake(op, **args)`` drives the fake host's test side (``deploy``,
``setCheck``, ``log``, ``finishChange``, ``set``, ``held``, ``deployEvent``) and any of its operations,
straight, not through the relay; a refusal comes back as ``{"error": kind}``. Without ``host`` the
host routes answer "not built".

``table`` is a route table (schemas/config/relay-routes.schema.json); ``secrets`` maps each
``${NAME}`` the table uses to its made-up value, as a platform's secret store would. The time and
tick calls go to control paths that need a random token only this object holds; the core never
sees them. Raises RuntimeError if node is missing or the relay doesn't start.
"""

from __future__ import annotations

import json
import os
import secrets as _secrets
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

CORE = Path(__file__).resolve().parents[2] / "relay" / "core.js"
FAKE_HOST = Path(__file__).resolve().parents[2] / "adapters" / "host" / "fake" / "fake_host.js"

SERVER = r"""
import http from "node:http";
import { handle, tick } from "CORE_URL";
import { createFakeHost } from "FAKE_HOST_URL";

const conf = JSON.parse(process.env.LOCAL_RELAY_CONFIG);
// The alert task: each fire's fixed fields, kept in memory for the test to read.
const fired = [];
let fireAnswer = "ok";
const config = {
  table: conf.table, secret: (name) => conf.secrets[name], limits: conf.limits,
  probe: conf.targets ? async (url, timeoutMs) => {
    if (!Object.hasOwn(conf.targets, url)) throw new Error("no local address for this target");
    const started = Date.now();
    const res = await fetch(conf.targets[url], { signal: AbortSignal.timeout(timeoutMs) });
    await res.body?.cancel(); // the probe reads no body
    return { status: res.status, ms: Date.now() - started };
  } : undefined,
  fire: async (fields) => {
    if (fireAnswer === "fail") throw new Error("the alert task didn't start");
    fired.push(structuredClone(fields));
    return { ok: true };
  },
};
let now = Date.parse(conf.now);
const clock = () => now;
// The host: the fake one, on the relay's clock (relay/SHIM.md, "The host").
const fake = conf.host ? createFakeHost({ ...conf.host, clock }) : null;
if (fake) config.host = fake;
const POSITIONAL = { setCheck: ["deploy", "result"], log: ["deploy", "text"], set: null, held: ["target"] };
async function fakeCall(op, args) {
  if (!fake || typeof fake[op] !== "function") return { error: "no-such-op" };
  try {
    let got;
    if (op === "set") got = fake.set(args);
    else if (POSITIONAL[op]) got = fake[op](...POSITIONAL[op].map((k) => args[k]));
    else got = await fake[op](args);
    return { ok: got === undefined ? null : got };
  } catch (e) {
    if (typeof e.kind === "string") return { error: e.kind };
    throw e;
  }
}

// The store: one Map in one process, so read-after-write and compare-and-set on one key hold.
const data = new Map();
const store = {
  async get(key) { return data.has(key) ? { value: structuredClone(data.get(key).value), version: data.get(key).version } : null; },
  async cas(key, version, value) {
    const cur = data.get(key);
    if ((cur ? cur.version : null) !== version) return false;
    data.set(key, { value: structuredClone(value), version: (cur ? cur.version : 0) + 1 });
    return true;
  },
};

function send(res, status, body) {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
}

const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (chunk) => { body += chunk; });
  req.on("end", async () => {
    try {
      if (req.url.startsWith("/_local/")) {
        if (req.headers["x-local-control"] !== conf.control) return send(res, 401, { ok: false, error: "refused" });
        const args = JSON.parse(body || "{}");
        if (req.url === "/_local/time") { now = Date.parse(args.now); return send(res, 200, { ok: true }); }
        if (req.url === "/_local/fires") return send(res, 200, { ok: true, fires: fired });
        if (req.url === "/_local/host") return send(res, 200, await fakeCall(args.op, args.args || {}));
        if (req.url === "/_local/fire") { fireAnswer = args.answer; return send(res, 200, { ok: true }); }
        if (req.url === "/_local/tick") return send(res, 200, { ok: true, ...(await tick(args.schedule, store, clock, config)) });
        return send(res, 404, { ok: false, error: "no-such-route" });
      }
      const headers = {};
      for (const [k, v] of Object.entries(req.headers)) headers[k.toLowerCase()] = String(v);
      const out = await handle({ method: req.method, path: req.url, headers, body: body || null }, store, clock, config);
      send(res, out.status, out.body);
    } catch (e) {
      send(res, 500, { ok: false, error: "internal" });
    }
  });
});
server.listen(0, "127.0.0.1", () => { console.log(String(server.address().port)); });
"""


class LocalRelay:
    def __init__(self, table: dict, secrets: dict, now: str = "2026-12-31T02:00:00Z",
                 at_once: int | None = None, fire_limit: int | None = None, targets: dict | None = None,
                 host: dict | None = None):
        self.table, self.secrets, self.now, self.targets, self.host = table, secrets, now, targets, host
        self.limits = {"at_once": at_once, "fire_limit": fire_limit}
        self.url = None
        self._proc = None
        self._dir = None
        self._control = _secrets.token_hex(16)

    def __enter__(self):
        node = shutil.which("node")
        if not node:
            raise RuntimeError("node is not installed: the relay tests need it")
        self._dir = tempfile.TemporaryDirectory()
        script = Path(self._dir.name) / "local-relay.mjs"  # .mjs: an ES module whatever package.json says
        script.write_text(SERVER.replace("CORE_URL", CORE.as_uri()).replace("FAKE_HOST_URL", FAKE_HOST.as_uri()),
                          encoding="utf-8")
        env = dict(os.environ, LOCAL_RELAY_CONFIG=json.dumps(
            {"table": self.table, "secrets": self.secrets, "now": self.now, "control": self._control,
             "limits": self.limits, "targets": self.targets, "host": self.host}))
        self._proc = subprocess.Popen([node, str(script)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True, env=env, cwd=self._dir.name)
        line = self._proc.stdout.readline().strip()
        if not line.isdigit():
            self.__exit__(None, None, None)
            raise RuntimeError(f"the local relay didn't start: {line!r}")
        self.url = f"http://127.0.0.1:{line}"
        return self

    def __exit__(self, *exc):
        if self._proc:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            for stream in (self._proc.stdout, self._proc.stderr):
                if stream:
                    stream.close()
            self._proc = None
        if self._dir:
            self._dir.cleanup()
            self._dir = None
        return False

    def request(self, method: str, path: str, body=None, token: str | None = None, headers: dict | None = None):
        data = None if body is None else (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        req = urllib.request.Request(self.url + path, data=data, method=method)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        if token is not None:
            req.add_header("Authorization", f"Bearer {token}")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost, never a proxy
        try:
            with opener.open(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def get(self, route: str, token: str | None = None):
        return self.request("GET", f"/{route}", token=token)

    def post(self, sender: str, body, secret: str | None = None):
        return self.request("POST", f"/events/{sender}", body=body, token=secret)

    def set_time(self, when: str):
        datetime.fromisoformat(when.replace("Z", "+00:00"))  # a bad time fails here, not in node
        return self.request("POST", "/_local/time", {"now": when}, headers={"x-local-control": self._control})

    def tick(self, schedule: str = "5m"):
        return self.request("POST", "/_local/tick", {"schedule": schedule}, headers={"x-local-control": self._control})

    def fires(self) -> list:
        """The fixed fields of every fire the alert sender made, oldest first."""
        return self.request("POST", "/_local/fires", {}, headers={"x-local-control": self._control})[1]["fires"]

    def set_fire(self, answer: str):
        """"ok" (the default) or "fail": how the alert task answers the next fires."""
        if answer not in ("ok", "fail"):
            raise ValueError(f"answer is ok or fail, not {answer!r}")
        return self.request("POST", "/_local/fire", {"answer": answer}, headers={"x-local-control": self._control})

    def fake(self, op: str, **args):
        """Call the fake host straight (its test side or an operation); needs ``host``. -> {"ok": ...} or {"error": kind}."""
        return self.request("POST", "/_local/host", {"op": op, "args": args}, headers={"x-local-control": self._control})[1]
