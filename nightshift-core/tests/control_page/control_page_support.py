"""Shared helpers for the control page tests: run state.js under Node with a fixed clock."""
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAGE = ROOT / "control-page"
NODE = shutil.which("node")
NOW_DT = datetime(2026, 12, 30, 10, 10, tzinfo=timezone(timedelta(hours=8)))
NOW = int(NOW_DT.timestamp() * 1000)


def at(minutes_ago):
    return (NOW_DT - timedelta(minutes=minutes_ago)).isoformat()


def run(*cases):
    """Each case is (function name, args); returns the results in order."""
    if not NODE:
        pytest.skip("no JavaScript runtime (node) installed")
    out = subprocess.run([NODE, str(HERE / "run_state.cjs")], input=json.dumps([{"fn": f, "args": a} for f, a in cases]),
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def one(fn, *args):
    return run((fn, list(args)))[0]


def agent(role, kind="lead", factory="development", seen=5, limit=93600, state="running"):
    return {"role": role, "kind": kind, "factory": factory, "state": state, "last_seen": at(seen) if seen is not None else None,
            "limit": limit, "source": "status/agents.json"}


def block(name="development", state="running", written=5, **kw):
    b = {"name": name, "kind": "factory", "source": f"factories/{name}/status.json", "readable": True,
         "written_at": at(written), "state": state, "reason": "r", "open_work": 0, "run_deadline": None, "ended_at": None,
         "setup_todos_open": 0, "goal": None, "stuck": None,
         "icons": {"incident": {"key": None, "source": None}, "release": None,
                   "needs_you": {"count": 0, "items": [], "source": "status/waiting.json"},
                   "agents": {"running": 0, "all": 0, "items": [], "source": "status/agents.json"},
                   "in_progress": {"count": 0, "items": [], "source": "x"}, "blocked": {"count": 0, "items": [], "source": "x"}}}
    b.update(kw)
    return b


def page(blocks=None, agents=None, needs=None, **health):
    hi = {"tools_failing": [], "agents": agents if agents is not None else [agent("development-lead")],
          "threads": {"in_use": 1, "max": 6, "source": "status/agents.json"}, "readings": [],
          "status_files": [{"path": "factories/development/status.json", "readable": True, "written_at": at(5)}]}
    hi.update(health)
    return {"skill": "0.1.0", "written_at": at(2), "needs_you": needs or [], "latest": [], "freeze": [],
            "published": {"artifact": None},
            "blocks": (blocks if blocks is not None else [block()]) + [
                {"name": "orchestrator", "kind": "orchestrator", "source": "status/agents.json", "readable": True,
                 "written_at": at(2), "threads": {"in_use": 1, "max": 6, "source": "status/agents.json"}}],
            "health_inputs": hi}
