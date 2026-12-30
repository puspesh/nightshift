"""Shared fixture project for the steward tests (named uniquely so no other conftest shadows it).

A made-up project with one factory, ``dev``, whose type declares a code host.
The code host is the test double in fake_adapters/ (answers from
code-host.json); the task store is the real task files adapter.
"""
import json
import sys
import types
from pathlib import Path

NOW = "2026-12-30T07:00:00Z"
POLICY = "a" * 64
ADDRESS = "acme/app"  # the repo app's address in repo_settings: the code host only takes addresses
HERE = Path(__file__).resolve().parent
FAKES = HERE / "fake_adapters"
SCRIPTS = HERE.parents[1] / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import nslib  # noqa: E402
from nslib import adapters, ledger, records  # noqa: E402

NIGHTSHIFT = """skill: nightshift-core 0.1
time_zone: UTC
repos: [app]
repo_settings:
  app:
    address: acme/app
    visibility: private
services:
  code_host: fakehost
  task_store: files
threads_max: 6
incident_slots: 1
steward: "07:00"
factories: [dev]
"""

DEV = {
    "services": {"required": ["code_host"], "optional": ["task_store"]},
    "tools": {"code": {"role": "code_host"}},
    "scope": {"app": ["**"]},
    "agents": {"dev-lead": {"kind": "lead"}, "coder": {"kind": "worker"}},
    "triggers": [],
}


def agent(role, kind, factory=None, lead_number=None):
    a = {"role": role, "kind": kind, "factory": factory, "thread": "cmsg_01Example",
         "model": "opus", "standing": kind in ("lead", "steward", "orchestrator"),
         "state": "running", "last_seen": NOW}
    if lead_number is not None:
        a["lead_number"] = lead_number
    return a


def make_project(root: Path, monkeypatch, configs=None):
    """Write the project, stub config effective and add the fake adapters. Returns the configs dict."""
    configs = {"dev": json.loads(json.dumps(DEV))} if configs is None else configs
    (root / "nightshift.yaml").write_text(NIGHTSHIFT)
    status = root / "status"
    status.mkdir(parents=True, exist_ok=True)
    (status / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": [
        agent("orchestrator", "orchestrator", lead_number=1),
        agent("steward", "steward", lead_number=1),
        agent("dev-lead", "lead", "dev", lead_number=1),
    ]}))

    from nslib import effective as real_effective
    mod = types.ModuleType("nslib.effective")
    mod.__getattr__ = lambda name: getattr(real_effective, name)  # the rest stays real (PEP 562)
    mod.policy_hash = lambda root, factory=None: POLICY

    def cli(argv, ctx):
        factory = argv[argv.index("--factory") + 1]
        if factory not in configs:
            raise nslib.NotFound(f"no factory {factory}")
        return {"effective": configs[factory], "hash": POLICY}

    mod.cli = cli
    monkeypatch.setitem(sys.modules, "nslib.effective", mod)
    monkeypatch.setattr(nslib, "effective", mod, raising=False)
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [FAKES / role] + real(role))
    return configs


def ctx(root, role="steward", now=NOW):
    return records.make_ctx(root, role=role, now=records.parse_time(now), command="steward run")


def code_host(root: Path, commits=None, prs=None, down=False):
    (root.parent / "code-host.json").write_text(json.dumps(
        {"commits": {ADDRESS: commits or []}, "prs": {ADDRESS: prs or {}}, "down": down}))


def commit(sha, parents, time, trailers=None):
    return {"sha": sha, "author": "Example Owner", "time": time, "parents": parents, "trailers": trailers or {}}


def event(root, kind, *, role="orchestrator", factory="dev", source="file:x.md", fields=None, now=NOW):
    c = records.make_ctx(root, role=role, now=records.parse_time(now))
    eid, _ = ledger.append(c, kind, factory=factory, source=source, hash="c" * 64,
                           fields={"policy_hash": POLICY, **(fields or {})})
    return eid


def sha(ch):
    return ch * 40
