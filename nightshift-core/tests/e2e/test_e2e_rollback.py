"""S15 end to end: a broken deploy is rolled back once, frozen, fixed and promoted, from the packaged skill
(host v1, acceptance check 5).

The project is set up from the unpacked zip as in test_e2e_incident.py: ``/factory init`` with a ``relay``
block, then a development factory with a site target, a host tool through the relay and ``rollback_previous``
as its one auto action. No relay is deployed (R-14), so the local relay (tests/relay/local_relay.py) runs
``relay/core.js`` with the fake host (adapters/host/fake/) behind it, here one that holds deploys after a
rollback; the unpacked copy of its manifest says so too. A small local site answers what the live deploy's
check says, so the relay's own uptime check sees the outage, and the alert comes down the incidents path:
fire, triage line, ``triage take``, the standing lead. What the newest deploy holds is read through the
packaged code host adapter from the fake code host (fake_gh.py); nothing in the pre-check is stubbed.
The fake lead, reviewer and orchestrator each do only their own part, as roles/lead.md ("Rolling back")
says. Every token, key, address and name here is made up.
"""

from __future__ import annotations

import http.client
import http.server
import json
import sys
import threading
import urllib.error

import pytest

from e2e_support import ADDRESS, BASE, CORE, Project, block, build_and_unpack, fake_gh, fm
from nslib import ledger, records
from test_scenario import FACTORY, NIGHTSHIFT, PRINCIPLES, WORK_PLAN, hash_of, open_branch_pr

sys.path.insert(0, str(CORE / "tests" / "relay"))
import local_relay  # noqa: E402
from local_relay import LocalRelay  # noqa: E402

LEAD, REVIEWER = "dev-lead", "code-reviewer"
VERSION = (CORE / "relay" / "VERSION").read_text().strip()
URL = "https://example-site.invalid/"
ROUTES = ("health", "keys", "uptime", "status", "deploys", "logs", "rollback", "promote")
TOKENS = {r: f"made-up-{r}-pass" for r in ROUTES}
SECRETS = {f"RELAY_{r.upper()}_TOKEN": t for r, t in TOKENS.items()}
# The routes each role's grant gives it: only the lead can change the host, through the relay.
GRANTS = {LEAD: ("keys", "status", "deploys", "logs", "rollback", "promote"), REVIEWER: ("status",),
          "steward": ("health", "keys", "deploys"), "orchestrator": ("health", "keys")}
TABLE = {
    "routes": {r: {"token": f"${{RELAY_{r.upper()}_TOKEN}}"} for r in ROUTES},
    "senders": [],
    "monitors": [{"monitor": "example-site", "factory": "dev", "severity": "urgent", "target": URL,
                  "check": {"expect_status": 200, "timeout_ms": 2000}}],
}
CONFIG = (NIGHTSHIFT.replace("  task_store: files\n", "  task_store: files\n  host: fake\n")
          + f"relay:\n  version: \"{VERSION}\"\n  url: https://relay.example.invalid\n"
          + f"  routes: [{', '.join(ROUTES)}]\n")
SITE_FACTORY = FACTORY + f"""  host:
    role: host
    via: relay
    routes: [status, deploys, logs, rollback, promote]
agents:
  dev-lead:
    kind: lead
    lifetime: persistent
    tools: [code, tasks, host]
  code-reviewer:
    kind: reviewer
    lifetime: transitory
    tools: [code, "host:status"]
actions:
  rollback_previous: auto
targets:
  - kind: site
    name: site
    url: {URL}
"""
DESIGN = "# Pricing toggle\n\n## Risks and rollback\n\nsafe to roll back: yes. Each task is a revert PR.\n"
STATUS = {"state": "running", "reason": "on call", "current_task": None, "taken": [], "plans": [], "tasks": [],
          "last_runs": [], "goals": [], "pending_checks": [], "open_requests": []}


class Site:
    """The target: 200 while the live deploy passes its check, 503 while it fails."""

    def __init__(self):
        self.up = True
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if site.up else 503)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    """The unpacked skill, its copy of the fake host's manifest set to hold deploys after a rollback."""
    folder = build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]
    manifest = folder / "adapters" / "host" / "fake" / "adapter.yaml"
    text = manifest.read_text()
    assert text.count("hold_after_rollback: false") == 1
    manifest.write_text(text.replace("hold_after_rollback: false", "hold_after_rollback: true"))
    return folder


@pytest.fixture
def site():
    s = Site()
    yield s
    s.close()


HOST_LINE = "if (fake) config.host = fake;"
STOPPING_HOST = """let stopNext = false;
if (fake) {
  fake.stopNext = () => { stopNext = true; };
  config.host = { ...fake, rollback: async (args) => {
    const done = await fake.rollback(args);
    if (!stopNext) return done;
    stopNext = false;
    server.closeAllConnections(); // the relay is gone: its caller and its own record get no answer
    return new Promise(() => {});
  } };
}"""


@pytest.fixture
def relay(site, monkeypatch):
    """The local relay with the fake host. After ``relay.fake("stopNext")`` it stops once, between
    recording the next rollback and recording the host's answer to it."""
    assert local_relay.SERVER.count(HOST_LINE) == 1
    monkeypatch.setattr(local_relay, "SERVER", local_relay.SERVER.replace(HOST_LINE, STOPPING_HOST))
    with LocalRelay(TABLE, SECRETS, now="2026-12-30T09:00:00Z", at_once=5, targets={URL: site.url},
                    host={"capabilities": {"hold_after_rollback": True}, "switches": {}}) as r:
        yield r


class World:
    """The project, its relay and its site, with the steps the agents and the owner take."""

    def __init__(self, p: Project, relay: LocalRelay, site: Site):
        self.p, self.relay, self.site = p, relay, site

    # ------------------------------------------------------------- the agents' calls

    def ok(self, role, *args, body=None):
        code, out = self.run(role, *args, body=body)
        assert code == 0, (args, out)
        return out

    def run(self, role, *args, body=None):
        """ns.py with only the route tokens the role's grant puts in its environment."""
        self.p.env = {k: v for k, v in self.p.env.items() if k not in SECRETS}
        self.p.env.update({f"RELAY_{r.upper()}_TOKEN": TOKENS[r] for r in GRANTS.get(role, ())})
        return self.p.run(role, *args, body=body)

    def lead_number(self) -> int:
        return next(a for a in self.p.json("status/agents.json")["agents"] if a["role"] == LEAD)["lead_number"]

    def incident(self, sub, key, *args):
        return self.ok(LEAD, "incident", sub, "--factory", "dev", "--key", key, "--lead-number",
                       self.lead_number(), *args)

    def change_host(self, route, **body):
        """The lead's rollback or promote, sent to the relay with its own route token."""
        assert route in GRANTS[LEAD]
        return self.relay.request("POST", f"/{route}", {"target": "site", **body}, token=TOKENS[route])

    # ------------------------------------------------------------- the code host and the host

    def open_pr(self, branch, title):
        return open_branch_pr(self.p, "coder-1", branch, title, f"{title} work")

    def merge(self, branch, task):
        """An agent's approved merge into the base branch, recorded done with its commit and its task."""
        pr = self.open_pr(branch, f"{task}: pricing toggle")
        content = hash_of(self.p, pr["head_sha"])
        intent = self.ok(*self.merge_intent(pr, self.approved("merge", content, "merge_code_pr", "Merge a PR")))["intent"]
        merged = self.ok(LEAD, "code", "merge", "--repo", ADDRESS, "--pr", pr["number"], "--expected-head",
                         pr["head_sha"], "--intent", intent, "--factory", "dev")
        self.ok(LEAD, "effect", "done", intent, "--set", f"merge_sha={merged['merge_sha']}", "--set",
                f"content_hash={content}", "--set", f"task=pricing-toggle/v1/{task}", "--set", f"short={task} merged")
        return merged["merge_sha"]

    def merge_intent(self, pr, approval):
        """The arguments of the lead's intent for this PR under the owner's approval."""
        head = pr["head_sha"]
        return [LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev", "--key",
                f"repo={ADDRESS},pr={pr['number']},head_commit={head}", "--content-hash", hash_of(self.p, head),
                "--approval", approval]

    def approved(self, for_, content, effect, short):
        rid = self.p.request(LEAD, {"kind": "approval", "short": short, "for": for_, "what": short,
                                    "hash": content, "effect_type": effect, "evidence": ["file:nightshift.yaml"],
                                    "undo": "the registry's undo", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
        self.p.ask_owner(rid, content)
        return self.p.owner_approves(rid, for_, content, factory="dev")

    def deploy(self, when, commit, check="pass"):
        """Deploy on merge, the host's own behaviour: a production deploy of the commit."""
        self.time(when)
        out = self.relay.fake("deploy", target="site", commit=commit, check=check, logs=[f"made-up line for {check}"])
        self.sync()
        return out["ok"]

    def live(self):
        listed = self.relay.fake("listDeploys", target="site")["ok"]
        return next(d for d in listed["deploys"] if d["deploy"] == listed["live"])

    def host_changes(self):
        return [(c["kind"], c["live"]) for c in self.relay.fake("listDeploys", target="site")["ok"]["changes"]]

    def sync(self):
        self.site.up = self.live()["check"] == "pass"

    def time(self, when):
        assert self.relay.set_time(when)[0] == 200

    def tick(self, when, schedule="5m"):
        self.time(when)
        status, out = self.relay.tick(schedule)
        assert status == 200, out

    # ------------------------------------------------------------- the incidents path

    def hand_over(self, fire):
        """Triage's one line, taken by the orchestrator; the lead opens the incident. Returns its key."""
        given = [a for k, v in fire.items() if v is not None
                 for a in ("--set", f"{k}={str(v).lower() if isinstance(v, bool) else v}")]
        line = self.ok("triage", "triage", "line", *given)["line"]
        out = self.ok("orchestrator", "triage", "take", line)
        self.incident("open", fire["key"], "--intake", out["intake"])
        return out

    def precheck(self, key):
        return self.ok(LEAD, "host", "precheck", "--factory", "dev", "--incident", key,
                       "--plan-dir", self.p.tmp / "plan")

    def rollback_intent(self, answer):
        """The auto intent, under the policy hash in force, keyed by the pre-check's answer."""
        policy = self.ok("orchestrator", "policy", "render", "--factory", "dev")["policy_hash"]
        key = ",".join(f"{k}={answer[k]}" for k in ("target", "from_deploy", "to_deploy"))
        return self.ok(LEAD, "effect", "intent", "rollback_previous", "--factory", "dev", "--key", key,
                       "--content-hash", hash_of(self.p, key), "--auto", policy)["intent"]

    def changes_in_ledger(self):
        return [(e["kind"], e["effect_type"], e["role"]) for e in ledger.events(self.p.root)
                if e.get("effect_type") in ("rollback_previous", "promote")]

    def verified_by_the_reviewer(self, intent, deploy):
        """Another role checks the change from the host's own status, never from the lead's words."""
        code, out = self.run(LEAD, "effect", "check", intent, "--result", "verified", "--set", f"live={deploy}")
        assert code == 3, out
        status = self.ok(REVIEWER, "host", "status", "--factory", "dev")
        assert (status["target"], status["live"], status["check"]) == ("site", deploy, "pass")
        self.ok(REVIEWER, "effect", "check", intent, "--result", "verified", "--set", f"live={status['live']}",
                "--set", f"check={status['check']}")


@pytest.fixture
def world(tmp_path, skill, relay, site):
    """Init, the factory and its lead; the two merges of one two-task plan, each deployed: the first passes,
    the second breaks the site, and the relay's own check opens an urgent key for it."""
    p = Project(tmp_path, skill)
    (p.files / "principles.md").write_text(PRINCIPLES)
    out = p.ok("orchestrator", "init", body=fm({"short": "Set up nightshift"},
                                               block("nightshift.yaml", CONFIG) + "\n"
                                               + block("principles.md", PRINCIPLES, "markdown")))
    change = {"id": out["change"], "hash": out["hash"], "short": "Set up nightshift",
              "path": f"changes/{out['change']}.md"}
    assert p.validate(change["id"])["findings"] == []
    p.approve_change(change)
    p.drive(change["id"], {"orchestrator": (None, None), "steward": (None, None)})
    made = p.ok("orchestrator", "change", "propose", "--factory", "dev",
                body=fm({"command": "/factory new development", "short": "New dev factory",
                         "type_from": str(skill / "types" / "development")},
                        block("factories/dev/factory.yaml", SITE_FACTORY)))
    assert p.validate(made["id"])["findings"] == []
    p.approve_change(made)
    p.drive(made["id"], {LEAD: ("dev", "lead")})
    p.ok("orchestrator", "agents", "set", REVIEWER, "--thread", "cmsg_01Examplecodereviewer", "--model", "fable",
         "--factory", "dev", "--kind", "reviewer")
    ns = p.root / "nightshift.yaml"
    ns.write_text(ns.read_text().replace("https://relay.example.invalid", relay.url))

    w = World(p, relay, site)
    w.ok(LEAD, "status", "write", "--factory", "dev", "--lead-number", w.lead_number(), body=json.dumps(STATUS))
    plan = tmp_path / "plan"  # the lead's checkout of the merged plan
    plan.mkdir()
    (plan / "design.md").write_text(DESIGN)
    (plan / "work-plan.md").write_text(WORK_PLAN)
    w.good = w.deploy("2026-12-30T09:00:00Z", w.merge("task/pricing-toggle-t1", "T1"))
    w.tick("2026-12-30T09:01:00Z")
    assert relay.fires() == []
    w.bad = w.deploy("2026-12-30T10:00:00Z", w.merge("task/pricing-toggle-t2", "T2"), check="fail")
    w.tick("2026-12-30T10:05:00Z")
    w.tick("2026-12-30T10:10:00Z")
    [w.fire] = relay.fires()
    return w


# --------------------------------------------------------------------------


def test_a_broken_deploy_is_rolled_back_frozen_fixed_and_promoted(world):
    w, p = world, world.p

    # The alert reaches the standing lead by the incidents path.
    assert (w.fire["kind"], w.fire["severity"], w.fire["test"]) == ("down", "urgent", False)
    key = w.fire["key"]
    wake = w.hand_over(w.fire)["wake"]
    assert (wake["to"], wake["role"]) == ("lead", LEAD)

    # The pre-check says yes, from what the code host says the newest deploy holds.
    p.gh_do(lambda s: s.update(calls=[]))
    answer = w.precheck(key)
    assert answer["answer"] == "yes", answer
    assert (answer["from_deploy"], answer["to_deploy"]) == (w.bad, w.good)
    assert answer["held_commits"] == [p.gh()["repos"][ADDRESS]["branches"][BASE]]
    assert answer["task"] == "pricing-toggle/v1/T2"
    assert any(f"/commits?sha={BASE}" in path for _, path in p.gh()["calls"])  # the log, not a list from the test

    # The rollback is an auto effect: intent, the relay's rollback, done, and a check by another role.
    intent = w.rollback_intent(answer)
    status, out = w.change_host("rollback", to=answer["to_deploy"], incident=key, effect=intent)
    assert (status, out["live"]) == (200, w.good), out
    w.sync()
    done = w.ok(LEAD, "effect", "done", intent, "--set", f"live={out['live']}", "--set", f"key={out['key']}")["event"]
    w.verified_by_the_reviewer(intent, w.good)
    assert w.changes_in_ledger() == [("intent", "rollback_previous", LEAD), ("done", "rollback_previous", LEAD),
                                     ("verified", "rollback_previous", REVIEWER)]
    [written] = [e for e in ledger.events(p.root, kind="intent") if e["effect_type"] == "rollback_previous"]
    assert written["auto_policy"] == written["policy_hash"] and "approval" not in written

    # The freeze holds an approved merge from the done event on, before any announcement.
    other = w.open_pr("task/other-work", "Other work")
    approval = w.approved("merge", hash_of(p, other["head_sha"]), "merge_code_pr", "Merge other work")
    code, held = w.run(*w.merge_intent(other, approval))
    assert (code, held["error"]["code"], held["rollback"], held["target"]) == (3, "frozen", done, "site"), held
    assert w.ok("orchestrator", "announce", "list", "--for", LEAD)["announcements"] == []

    # The lead saves the short-lived logs, asks "now" for the announcement and raises the promote to-do.
    lines = w.ok(LEAD, "host", "logs", "--factory", "dev", "--deploy", w.bad)
    assert lines["trust"] == "untrusted" and [x["text"] for x in lines["lines"]] == ["made-up line for fail"]
    logs = p.root / "factories" / "dev" / "logs" / "rolled-back-deploy.json"
    logs.parent.mkdir(parents=True, exist_ok=True)
    logs.write_text(json.dumps(lines["lines"]))
    w.incident("add", key, "--logs", "file:factories/dev/logs/rolled-back-deploy.json")
    ask = p.request(LEAD, {"kind": "ask-orchestrator", "short": "Announce the freeze", "urgency": "now",
                           "topic": f"freeze:site:{done}",
                           "question": f"Announce 'deploys frozen until promote' to every factory on site, holding "
                                       f"merge_code_pr. Rollback {done}; no other factory's merge was in the deploy."}, "dev")
    todo = p.request(LEAD, {"kind": "todo", "short": "Fix, then promote", "urgency": "now",
                            "what": "Merge the fix or a revert, then promote it.",
                            "useful_until": "2027-01-06T10:00:00Z"}, "dev")
    asked = {r: records.read(next(p.root.rglob(f"{r}.md")))[0] for r in (ask, todo)}
    assert [(a["kind"], a["urgency"]) for a in asked.values()] == [("ask-orchestrator", "now"), ("todo", "now")]
    assert done in asked[ask]["question"]
    sent = w.ok("orchestrator", "announce", "send", "--audience", "factory:dev", "--text", "Deploys frozen until promote.",
                "--why", "The site was rolled back.", "--urgency", "urgent", "--expires", "2026-12-31T10:00:00Z",
                "--holds", "merge_code_pr", "--request", ask)
    assert LEAD in [t["role"] for t in sent["threads"]]
    w.incident("close", key, "--outcome", "rolled-back", "--source", f"ledger:{done}")

    # The site is back, so the relay's own checks close the key.
    w.tick("2026-12-30T10:15:00Z")
    w.tick("2026-12-30T10:20:00Z")
    [closed] = [k for k in w.ok("orchestrator", "relay", "keys")["keys"] if k["id"] == key]
    assert closed["closed_by"] == "up"

    # The owner merges the fix on the code host. The host builds it and holds it: nothing goes live by itself.
    fix = w.open_pr("task/toggle-fix", "Fix the toggle")
    fixed = w.deploy("2026-12-30T11:00:00Z", p.gh_do(fake_gh.owner_merge, ADDRESS, fix["number"]))
    assert w.live()["deploy"] == w.good
    code, held = w.run(*w.merge_intent(other, approval))
    assert (code, held["error"]["code"]) == (3, "frozen")

    # A promote is never auto; under the owner's approval it runs, and its done event ends the freeze.
    promoted = f"target=site,deploy={fixed}"
    content = hash_of(p, promoted)
    args = [LEAD, "effect", "intent", "promote", "--factory", "dev", "--key", promoted, "--content-hash", content]
    code, out = w.run(*args, "--auto", written["policy_hash"])
    assert code == 3 and "promote is never auto" in out["error"]["message"], out
    promote = w.ok(*args, "--approval", w.approved("effect", content, "promote", "Promote the fix"))["intent"]
    status, out = w.change_host("promote", deploy=fixed, effect=promote)
    assert (status, out["live"]) == (200, fixed), out
    w.sync()
    ended = w.ok(LEAD, "effect", "done", promote, "--set", f"live={out['live']}")["event"]
    w.verified_by_the_reviewer(promote, fixed)
    w.ok("orchestrator", "announce", "end", sent["id"], "--source", f"ledger:{ended}")
    assert w.ok(*w.merge_intent(other, approval))["intent"]

    # One rollback and one promote on the host, each explained by the ledger to the steward.
    assert w.host_changes() == [("rollback", w.good), ("promote", fixed)]
    checked = w.ok("steward", "steward", "check", "--only", "deploys")["checks"][0]
    assert checked["result"] == "pass", checked
    left = p.ok("orchestrator", "effect", "open", "--factory", "dev")
    assert not [e for e in left["open"] + left["unchecked"] + left["due"] if e["effect_type"] in ("rollback_previous", "promote")]

    # No token in any file of the project.
    for f in p.root.rglob("*"):
        if f.is_file():
            assert not any(t in f.read_text(errors="replace") for t in TOKENS.values()), f


def test_a_test_alert_runs_the_precheck_and_never_rolls_back(world):
    """Even while the live deploy is broken: the pre-check answers no, and the relay refuses the key too."""
    w = world
    w.tick("2026-12-30T10:12:00Z", "weekly")
    [fire] = [f for f in w.relay.fires() if f["test"]]
    w.hand_over(fire)
    answer = w.precheck(fire["key"])
    assert (answer["rollback"], answer["answer"], answer["reason"]) == (False, "no", "test-alert")
    status, out = w.change_host("rollback", to=w.good, incident=fire["key"], effect="made-up-intent")
    assert (status, out["error"]) == (422, "test-key")
    assert w.live()["deploy"] == w.bad and w.host_changes() == []
    assert w.changes_in_ledger() == []
    w.incident("close", fire["key"], "--outcome", "recovered")


def test_a_relay_that_stops_mid_rollback_is_settled_from_the_hosts_list(world):
    """The host rolled back, but the relay stopped before it recorded the answer: the next request settles
    the change from the host's list, and nothing is rolled back twice."""
    w = world
    key = w.fire["key"]
    w.hand_over(w.fire)
    answer = w.precheck(key)
    intent = w.rollback_intent(answer)
    call = {"to": answer["to_deploy"], "incident": key, "effect": intent}
    w.relay.fake("stopNext")
    with pytest.raises((urllib.error.URLError, http.client.HTTPException, ConnectionError)):
        w.change_host("rollback", **call)
    assert [e["effect_id"] for e in w.p.ok("orchestrator", "effect", "open", "--factory", "dev")["open"]] == [intent]

    # The same request again: settled as done, so a repeat, not "outcome-unknown", and not run again.
    status, out = w.change_host("rollback", **call)
    assert (status, out["error"]) == (409, "repeated"), out
    assert w.host_changes() == [("rollback", w.good)]
    w.sync()
    live = w.ok(LEAD, "host", "status", "--factory", "dev")
    assert (live["live"], live["check"]) == (w.good, "pass")
    w.ok(LEAD, "effect", "done", intent, "--set", f"live={live['live']}")
    w.verified_by_the_reviewer(intent, w.good)
    assert [k for k, *_ in w.changes_in_ledger()] == ["intent", "done", "verified"]
