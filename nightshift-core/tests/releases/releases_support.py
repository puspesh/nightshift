"""A project for the releases tests: one factory whose type brings a host effect, and ledger
events written as the effect steps write them, at chosen times.

No conftest.py here on purpose: other folders import theirs by name.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from nslib import adapters, hashing, ledger, records  # noqa: E402

NOW = datetime(2026, 12, 30, 16, 0, 0, tzinfo=timezone.utc)
HASH = hashing.digest("content")

ROLLBACK = {
    "name": "rollback_site", "version": 1, "summary": "Roll the site back to an earlier deploy.",
    "through": {"role": "host"}, "executor": {"who": ["lead"], "operation": "rollback"}, "pre_check": [],
    "key": ["target", "deploy", "incident"], "search": None,
    "verified_when": [{"id": "live", "text": "the earlier deploy is live"}], "verifiable": True,
    "undo": {"text": "promote the newer deploy again"}, "checker": "reviewer", "release_kind": "rollback",
    "may_duplicate": False, "never_auto": False,
}
NIGHTSHIFT = {
    "skill": "nightshift-core 0.1", "time_zone": "UTC", "repos": ["app"],
    "services": {"code_host": "fakecode", "host": "fakehost"}, "threads_max": 6, "incident_slots": 1,
    "steward": "07:00", "models": {"default": "opus", "reviewer": "fable"}, "factories": ["acme"],
}
TYPE = {
    "type": "devtype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["code_host"], "optional": ["host"]}, "mode": "hands-on", "lifetime": "always-on",
    "registry": "registry.yaml", "tools": {"code": {"role": "code_host"}, "site": {"role": "host"}},
    "agents": {"acme-lead": {"kind": "lead", "lifetime": "persistent"}},
    "actions": {"merge_code_pr": "approval", "rollback_site": "auto"}, "triggers": [{"kind": "request"}],
}
CAPABILITIES = {"rollback_depth": 1, "one_change_at_a_time": True}


class Ctx:
    def __init__(self, root, role, now=NOW):
        self.root, self.role, self.run, self.now, self.command = Path(root), role, None, now, "releases"


class Project:
    def __init__(self, root: Path, tmp: Path, monkeypatch):
        self.root = Path(root)
        (self.root / "nightshift.yaml").write_text(records.dump_yaml(NIGHTSHIFT))
        tdir = self.root / "factories" / "acme" / "type"
        tdir.mkdir(parents=True)
        (tdir / "type.yaml").write_text(records.dump_yaml(TYPE))
        (tdir / "registry.yaml").write_text(records.dump_yaml({"rollback_site": ROLLBACK}))
        (self.root / "factories" / "acme" / "factory.yaml").write_text(records.dump_yaml({"factory": "acme"}))
        (self.root / "status").mkdir()
        agents = [{"role": r, "kind": k, "factory": f, "thread": "coordinator" if k == "orchestrator" else
                   "cmsg_01Example" + r.replace("-", ""), "model": "opus", "standing": True, "state": "running",
                   "last_seen": "2026-12-30T09:00:00Z", "lead_number": 1}
                  for r, k, f in [("orchestrator", "orchestrator", None), ("acme-lead", "lead", "acme")]]
        (self.root / "status" / "agents.json").write_text(json.dumps({"agents": agents}))
        base = tmp / "adapters"
        host = base / "host" / "fakehost"
        host.mkdir(parents=True)
        (host / "adapter.py").write_text("def cli(argv, ctx):\n    return {}\n")
        (host / "adapter.yaml").write_text(records.dump_yaml({"name": "fakehost", "role": "host",
                                                              "capabilities": CAPABILITIES}))
        monkeypatch.setattr(adapters, "search_dirs", lambda role: [base / role])

    def at(self, hours_ago: float, role="acme-lead"):
        return Ctx(self.root, role, NOW - timedelta(hours=hours_ago))

    def effect(self, hours_ago, effect_type="merge_code_pr", key=None, evidence=None, auto=False,
               result="done", factory="acme"):
        """An intent and its result, written `hours_ago` before NOW (the result a minute later). Returns the intent id."""
        key = key or {"repo": "app", "pr": 42, "head_commit": "9f8e7d6"}
        fields = {"effect_type": effect_type, "effect_key": ";".join(f"{k}={v}" for k, v in key.items()),
                  "key_fields": key, "executor": "lead", "pre_check": [], "policy_hash": HASH}
        if auto:
            fields["auto_policy"] = HASH
        else:
            fields["approval"] = "orchestrator-20261230T080000Z-ap01"
        intent, _ = ledger.append(self.at(hours_ago), "intent", factory=factory,
                                  source={"kind": "ledger", "id": "orchestrator-20261230T080000Z-ap01"},
                                  hash=HASH, fields=fields)
        if result:
            role = "orchestrator" if result == "done-by-owner" else "acme-lead"
            src = {"kind": "message", "id": "owner-msg-1"} if result == "done-by-owner" else {"kind": "ledger", "id": intent}
            ledger.append(self.at(hours_ago - 1 / 60, role), result, factory=factory, source=src, hash=HASH,
                          fields={"effect_type": effect_type, "effect_key": fields["effect_key"], "effect_id": intent,
                                  "evidence": evidence if evidence is not None else {"deploy": "dpl-1", "url": "https://example.invalid/pr/42"},
                                  "content_matches": True, "policy_hash": HASH})
        return intent

    def check(self, intent, kind, hours_ago, **extra):
        return ledger.append(self.at(hours_ago, "code-reviewer"), kind, factory="acme",
                             source={"kind": "ledger", "id": intent}, hash=HASH,
                             fields={"effect_type": "merge_code_pr", "effect_key": "x", "effect_id": intent,
                                     "evidence": {"note": "checked"}, "checker": "code-reviewer", "policy_hash": HASH,
                                     **extra})[0]
