"""Helpers for the ns.py tests: run commands in-process, and stand in for T6's policy hash."""

import json
import sys
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ns  # noqa: E402
import nslib  # noqa: E402

POLICY = "a" * 64
NOW = "2026-12-30T10:00:00Z"


@pytest.fixture
def effective_stub(monkeypatch):
    """A stand-in nslib.effective: policy_hash, and cli("effective") from a dict per factory."""
    configs = {}
    mod = types.ModuleType("nslib.effective")
    mod.policy_hash = lambda root, factory=None: POLICY if factory is None else (
        nslib.hashing.digest(json.dumps(configs.get(factory, {}), sort_keys=True)))

    def cli(argv, ctx):
        factory = argv[argv.index("--factory") + 1]
        if factory not in configs:
            raise nslib.NotFound(f"no factory {factory}")
        return {"effective": configs[factory], "hash": mod.policy_hash(ctx.root, factory)}

    mod.cli = cli
    monkeypatch.setitem(sys.modules, "nslib.effective", mod)
    monkeypatch.setattr(nslib, "effective", mod, raising=False)
    return configs


@pytest.fixture
def run(ns_root, capsys, effective_stub):
    """run("--role", "orchestrator", "record", "write", ...) -> (exit code, JSON output)."""

    def _run(*args, now=NOW, stdin=None, monkeypatch=None):
        argv = ["--root", str(ns_root), "--now", now, *args]
        code = ns.main(argv)
        out = capsys.readouterr().out
        lines = out.strip().splitlines()
        assert len(lines) == 1, out
        return code, json.loads(lines[0])

    return _run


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


@pytest.fixture
def write_file(tmp_path):
    def _w(name, text):
        p = tmp_path / name
        p.write_text(text)
        return str(p)
    return _w
