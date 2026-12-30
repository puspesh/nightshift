"""Helpers and fixtures for the effect step tests (T5).

There is no conftest.py in this folder on purpose: other test folders import
from theirs by name (``from conftest import ...``), and a second conftest.py
would shadow theirs. test_effects.py imports the fixtures from here.

The tests run on the real modules effects.py calls: nslib.ledger and
nslib.records (T4) and nslib.effective (T6). ``Project`` writes a real
``nightshift/`` folder (nightshift.yaml and one factory with a pinned type,
its registry file and factory.yaml), so the rules, the policy hash and the
merged registry come from effective.py exactly as in a project. The core
registry entries (merge_code_pr, env_var_change) are the repo's own files.

A fake adapter (``fake_adapter`` below) plays the outside service:
it keeps the effects that "happened" in a file, so a test can act, skip the
log (a crash), and see the search find it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nslib import effects, hashing, ledger, records

NOW = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
HASH_A = hashing.digest("content A")
HASH_B = hashing.digest("content B")


# ---------------------------------------------------------------- project

# A content-style effect the type brings itself: done through a connector, so
# no adapter and no search.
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
    "models": {"default": "opus", "reviewer": "fable"}, "factories": ["dev"],
}

TYPE = {
    "type": "devtype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["code_host"], "optional": ["host"]}, "mode": "hands-on", "lifetime": "always-on",
    "registry": "registry.yaml",
    "tools": {"code": {"role": "code_host"}},
    "agents": {
        "dev-lead": {"kind": "lead", "lifetime": "persistent", "tools": ["code"]},
        "coder": {"kind": "worker", "lifetime": "transitory", "max_at_once": 3, "tools": ["code"]},
        "reviewer": {"kind": "reviewer", "lifetime": "transitory", "model": "different-from-worker"},
    },
    "actions": {"merge_code_pr": "approval", "env_var_change": "approval", "publish_post": "auto"},
    "triggers": [{"kind": "request"}],
}


class Ctx:
    def __init__(self, root, role, now=NOW):
        self.root, self.role, self.run, self.now, self.command = Path(root), role, None, now, "effect"


class Project:
    """A nightshift/ folder with one factory, the ledger, and helpers to write approvals."""

    def __init__(self, root):
        self.root = Path(root)
        (self.root / "nightshift.yaml").write_text(records.dump_yaml(NIGHTSHIFT))
        tdir = self.root / "factories" / "dev" / "type"
        tdir.mkdir(parents=True)
        (tdir / "type.yaml").write_text(records.dump_yaml(TYPE))
        (tdir / "registry.yaml").write_text(records.dump_yaml({"publish_post": POST}))
        self.set_factory({})

    def set_factory(self, overrides: dict):
        """Write factory.yaml: the factory's overrides on top of the type."""
        (self.root / "factories" / "dev" / "factory.yaml").write_text(
            records.dump_yaml({"factory": "dev", **overrides}))

    @property
    def policy_hash(self):
        return effects._rules(self.root, "dev")[1]

    def ctx(self, role):
        return Ctx(self.root, role)

    def approval(self, hash=HASH_A, **over):
        fields = {"request": "dev-lead-20261230T090000Z-req1", "for": "effect", "approved_by": "owner",
                  "policy_hash": HASH_A}
        src = over.pop("source", {"kind": "card", "id": "decision-1"})
        role = over.pop("role", "orchestrator")
        fields.update(over)
        ident, _ = ledger.append(Ctx(self.root, role), "approval", factory="dev", source=src,
                                       hash=hash, fields=fields)
        return ident

    def run(self, role, *argv):
        return effects.cli(list(argv), self.ctx(role))


# ---------------------------------------------------------------- fixtures


@pytest.fixture
def project(ns_root):
    return Project(ns_root)


@pytest.fixture
def fake_adapter(tmp_path, monkeypatch):
    """adapters/code_host/fake/adapter.py: an outside world that remembers merges."""
    base = tmp_path / "adapters"
    folder = base / "code_host" / "fake"
    folder.mkdir(parents=True)
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"merged": {}, "searchable": True, "refuse": []}))
    folder.joinpath("adapter.py").write_text(
        "import json, pathlib\n"
        f"WORLD = pathlib.Path({str(world)!r})\n"
        "def _w(): return json.loads(WORLD.read_text())\n"
        "def effect_pre_check(effect_type, key, intent):\n"
        "    return [r for r in _w()['refuse']]\n"
        "def effect_search(operation, key, intent):\n"
        "    w = _w()\n"
        "    if not w['searchable']: return {'found': None, 'why': 'service down'}\n"
        "    sha = w['merged'].get(f\"{key['pr']}@{key['head_commit']}\")\n"
        "    return {'found': bool(sha), 'evidence': {'object_id': sha} if sha else {'note': 'not merged'}}\n"
        "def effect_check(effect_type, key, intent, done):\n"
        "    return {'result': 'verified', 'evidence': {'object_id': done['evidence'].get('object_id')}}\n"
    )
    monkeypatch.setattr(effects._adapters, "search_dirs", lambda role: [base / role])

    class World:
        def merge(self, pr, head):
            w = json.loads(world.read_text())
            w["merged"][f"{pr}@{head}"] = "m" * 40
            world.write_text(json.dumps(w))
            return "m" * 40

        def set(self, **kv):
            w = json.loads(world.read_text())
            w.update(kv)
            world.write_text(json.dumps(w))

    return World()
