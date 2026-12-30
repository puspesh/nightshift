"""A project folder for the announce tests: nightshift.yaml, one factory with a pinned type and
its registry, and status/agents.json. The rules and policy hash come from the real nslib.effective.

No conftest.py here on purpose: other folders import theirs by name.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ns  # noqa: E402
from nslib import records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"

POST = {
    "name": "publish_post", "version": 1, "summary": "Publish a post.", "through": {"connector": "social"},
    "executor": {"who": ["lead"]}, "pre_check": [], "key": ["post"], "search": None,
    "verified_when": [{"id": "live", "text": "post is live signed out"}], "verifiable": True,
    "undo": {"text": "delete the post"}, "checker": "reviewer", "release_kind": "post",
    "may_duplicate": True, "never_auto": False,
}

NIGHTSHIFT = {
    "skill": "nightshift-core 0.1", "time_zone": "UTC", "repos": ["app"],
    "services": {"code_host": "fake"}, "threads_max": 6, "incident_slots": 1, "steward": "07:00",
    "models": {"default": "opus", "reviewer": "fable"}, "factories": ["acme", "example-site"],
}

TYPE = {
    "type": "devtype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["code_host"], "optional": []}, "mode": "hands-on", "lifetime": "always-on",
    "registry": "registry.yaml", "tools": {"code": {"role": "code_host"}},
    "agents": {"dev-lead": {"kind": "lead", "lifetime": "persistent", "tools": ["code"]},
               "coder": {"kind": "worker", "lifetime": "transitory", "max_at_once": 3, "tools": ["code"]}},
    "actions": {"merge_code_pr": "approval", "publish_post": "auto"},
    "triggers": [{"kind": "request"}],
}


def thread(n: int) -> str:
    return f"cmsg_01Example{n:04d}"


def agent(role, kind, factory=None, thread_id=None, state="running"):
    a = {"role": role, "kind": kind, "factory": factory, "thread": thread_id, "model": "opus",
         "standing": kind in ("lead", "steward", "orchestrator"), "state": state, "last_seen": NOW}
    if a["standing"]:
        a["lead_number"] = 1
    return a


AGENTS = [
    agent("orchestrator", "orchestrator", None, "coordinator"),
    agent("acme-lead", "lead", "acme", thread(1)),
    agent("coder-1", "worker", "acme", thread(2)),
    agent("coder-2", "worker", "acme", thread(3)),
    agent("site-lead", "lead", "example-site", thread(4)),
    agent("helper", "worker", "acme", "coordinator"),
    agent("coder-9", "worker", "acme", thread(9), state="archived"),
]


class Project:
    def __init__(self, root: Path, capsys):
        self.root, self.capsys = Path(root), capsys
        (self.root / "nightshift.yaml").write_text(records.dump_yaml(NIGHTSHIFT))
        for f in NIGHTSHIFT["factories"]:
            tdir = self.root / "factories" / f / "type"
            tdir.mkdir(parents=True)
            (tdir / "type.yaml").write_text(records.dump_yaml(TYPE))
            (tdir / "registry.yaml").write_text(records.dump_yaml({"publish_post": POST}))
            (self.root / "factories" / f / "factory.yaml").write_text(records.dump_yaml({"factory": f}))
        self.set_agents(AGENTS)

    def set_agents(self, agents):
        d = self.root / "status"
        d.mkdir(exist_ok=True)
        (d / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": agents}))

    def run(self, role, *args, now=NOW):
        argv = ["--root", str(self.root), "--now", now] + (["--role", role] if role else []) + list(args)
        code = ns.main(argv)
        out = self.capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out
        return code, json.loads(out[0])

    def send(self, audience="all", urgency="normal", expires="2026-12-31T10:00:00Z", *extra, now=NOW):
        code, out = self.run("orchestrator", "announce", "send", "--audience", audience, "--text", "Hold merges.",
                             "--why", "A check is running.", "--urgency", urgency, "--expires", expires, *extra,
                             now=now)
        assert code == 0, out
        return out

    def events(self):
        from nslib import ledger
        return ledger.events(self.root, kind="announcement")
