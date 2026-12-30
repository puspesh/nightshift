"""Shared constants and record builders for the ns.py tests (named uniquely so other folders' conftest.py can't shadow it)."""

import json
from pathlib import Path

NOW = "2026-12-30T10:00:00Z"
POLICY = "a" * 64
SCRIPTS = Path(__file__).resolve().parents[2] / "skill" / "nightshift-core" / "scripts"


def write_agents(root, agents):
    d = Path(root) / "status"
    d.mkdir(parents=True, exist_ok=True)
    (d / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": agents}))


def agent(role, kind, factory=None, lead_number=None, **extra):
    a = {"role": role, "kind": kind, "factory": factory, "thread": "cmsg_01Example",
         "model": "opus", "standing": kind in ("lead", "steward", "orchestrator"),
         "state": "running", "last_seen": NOW, **extra}
    if lead_number is not None:
        a["lead_number"] = lead_number
    return a


def request_body(**over):
    fields = {
        "short": "Approve env var for flags", "kind": "approval", "factory": "development",
        "what": "Set FLAGS_URL", "why": "The toggle reads it", "urgency": "today",
        "deadline": None, "safe_default": "none", "blocks": ["pricing-toggle/v2/T4"],
        "for": "effect", "hash": "b" * 64, "evidence": ["docs/plans/pricing-toggle/design.md"],
        "undo": "restore the old value", "expires_at": "2027-01-06T10:02:11Z",
    }
    fields.update(over)
    return fields


