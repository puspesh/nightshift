"""Fixtures for the effect steps (T5).

effects.py calls three other modules: nslib.ledger and nslib.records (T4)
and nslib.effective (T6). Where those are built, the tests run against them.
Where one isn't there yet, a small stand-in below takes its place, written
to the interface the builders agreed (docs/cli.md and their replies), so
the effect steps can be tested on their own.

A fake adapter (``fake_adapter``) plays the outside service: it keeps the
effects that "happened" in a dict, so a test can act, skip the log (a
crash), and see the search find it.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

import nslib
from nslib import NotFound, hashing, ids

NOW = datetime(2026, 12, 30, 10, 0, 0, tzinfo=timezone.utc)
HASH_A = hashing.digest("content A")
HASH_B = hashing.digest("content B")


def _real(name):
    try:
        return importlib.import_module(f"nslib.{name}")
    except ImportError:
        return None


# ---------------------------------------------------------------- stand-ins

def _fake_records():
    m = types.ModuleType("nslib.records")

    def parse_sets(sets):
        out = {}
        for s in sets or []:
            k, _, v = s.partition("=")
            try:
                out[k] = json.loads(v) if v[:1] in "[{0123456789-" or v in ("true", "false", "null") else v
            except ValueError:
                out[k] = v
        return out

    def load_input(from_path, sets):
        fields = {}
        if from_path:
            fields.update(json.loads(Path(from_path).read_text()))
        fields.update(parse_sets(sets))
        return fields, ""

    m.parse_sets, m.load_input = parse_sets, load_input
    m.FAKE = True
    return m


def _fake_ledger():
    """Events kept as JSON files under ledger/<yyyy-mm>/, one per event, never overwritten."""
    m = types.ModuleType("nslib.ledger")

    def append(ctx, kind, *, factory, source, hash, fields, body=""):
        ev = {"skill": "0.1.0", "written_at": ctx.now.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind,
              "role": ctx.role, "factory": factory, "source": source, "hash": hash}
        ev.update(fields)
        ev.setdefault("policy_hash", HASH_A)
        folder = Path(ctx.root) / "ledger" / ctx.now.strftime("%Y-%m")
        n = len(list(folder.glob("*.json"))) if folder.exists() else 0
        ident = ids.new_id(ctx.role, now=ctx.now, rand=f"{n:04d}")
        ev["id"] = ident
        if kind == "intent" and not ev.get("effect_id"):
            ev["effect_id"] = ident
        path = ids.write_new(folder / f"{n:06d}-{ident}.json", json.dumps(ev))
        return ident, path.relative_to(ctx.root)

    def events(root, *, kind=None, factory=None, effect=None, request=None, since=None):
        out = []
        for p in sorted((Path(root) / "ledger").rglob("*.json")):
            ev = json.loads(p.read_text())
            if kind and ev["kind"] != kind:
                continue
            if factory and ev.get("factory") != factory:
                continue
            if effect and ev.get("effect_id") != effect:
                continue
            if request and ev.get("request") != request:
                continue
            ev["path"] = str(p.relative_to(root))
            out.append(ev)
        return out

    m.append, m.events = append, events
    m.FAKE = True
    return m


def _fake_effective():
    """Rules from <root>/_rules.json: {"<factory>" or "": rules}. Hash over canonical JSON."""
    m = types.ModuleType("nslib.effective")

    def rules_hash(rules):
        return hashing.digest(json.dumps(rules, sort_keys=True, separators=(",", ":")))

    def effective(root, factory, change=None):
        allr = json.loads((Path(root) / "_rules.json").read_text())
        rules = allr.get(factory or "")
        if rules is None:
            raise NotFound(f"no factory {factory}")
        return rules, rules_hash(rules)

    m.effective, m.rules_hash = effective, rules_hash
    m.FAKE = True
    return m


for _name, _make in (("records", _fake_records), ("ledger", _fake_ledger), ("effective", _fake_effective)):
    if _real(_name) is None:
        sys.modules[f"nslib.{_name}"] = _make()
        setattr(nslib, _name, sys.modules[f"nslib.{_name}"])

from nslib import effects  # noqa: E402  (after the stand-ins)

USING_FAKES = any(getattr(sys.modules[f"nslib.{n}"], "FAKE", False) for n in ("ledger", "records", "effective"))


# ---------------------------------------------------------------- project

MERGE = {
    "name": "merge_code_pr", "version": 1, "summary": "Merge a reviewed PR.",
    "through": {"role": "code_host"}, "executor": {"who": ["owner", "lead"], "operation": "merge"},
    "pre_check": [{"id": "reviewed-head", "text": "head is the reviewed commit"}],
    "key": ["pr", "head_commit"], "search": "find_merge",
    "verified_when": [{"id": "merged-is-reviewed", "text": "merged parent is reviewed"}],
    "verifiable": True, "undo": {"text": "revert PR"}, "checker": "reviewer",
    "release_kind": "deploy", "may_duplicate": False, "never_auto": False,
}
POST = {  # a content-style effect through a connector: no adapter, can't search
    "name": "publish_post", "version": 1, "summary": "Publish a post.", "through": {"connector": "social"},
    "executor": {"who": ["lead"]}, "pre_check": [], "key": ["post"], "search": None,
    "verified_when": [{"id": "live", "text": "post is live signed out"}], "verifiable": True,
    "undo": {"text": "delete the post"}, "checker": "reviewer", "release_kind": "post",
    "may_duplicate": True, "never_auto": False,
}
ENV = {
    "name": "env_var_change", "version": 1, "summary": "Change an env var.", "through": None,
    "executor": {"who": ["owner"]}, "pre_check": [], "key": ["variable", "target", "request"], "search": None,
    "verified_when": [{"id": "next-deploy", "text": "next deploy has it"}], "verifiable": True,
    "undo": {"text": "restore"}, "checker": "lead", "release_kind": "none",
    "may_duplicate": False, "never_auto": True,
}


def make_rules(actions=None, merge=None):
    return {
        "factory": "dev",
        "agents": {
            "dev-lead": {"kind": "lead"}, "coder": {"kind": "worker"}, "reviewer": {"kind": "reviewer"},
        },
        "tools": {"code": {"role": "code_host"}},
        "actions": actions if actions is not None else {"merge_code_pr": "approval", "publish_post": "auto"},
        "effects": {"merge_code_pr": merge or MERGE, "publish_post": POST, "env_var_change": ENV},
    }


class Ctx:
    def __init__(self, root, role, now=NOW):
        self.root, self.role, self.run, self.now, self.command = Path(root), role, None, now, "effect"


class Project:
    """A nightshift/ folder with one factory, the ledger, and helpers to write approvals."""

    def __init__(self, root):
        self.root = root
        self.set_rules(make_rules())

    def set_rules(self, rules):
        (self.root / "_rules.json").write_text(json.dumps({"": {"services": {"code_host": "fake"}}, "dev": rules}))
        self.rules = rules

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
        ident, _ = nslib.ledger.append(Ctx(self.root, role), "approval", factory="dev", source=src,
                                       hash=hash, fields=fields)
        return ident

    def run(self, role, *argv):
        return effects.cli(list(argv), self.ctx(role))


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
    monkeypatch.setattr(effects, "ADAPTER_DIRS", [base])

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
