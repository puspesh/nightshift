"""Helpers for the task files adapter tests: the adapter module and agents.json entries."""

import importlib.util
import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[3]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from nslib import records  # noqa: E402

ADAPTER_DIR = CORE / "adapters" / "task_store" / "files"
NOW = "2026-12-30T10:00:00Z"


def load_adapter():
    spec = importlib.util.spec_from_file_location("t7_task_files_adapter", ADAPTER_DIR / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def agent(role, kind, factory, lead_number=None, **extra):
    a = {"role": role, "kind": kind, "factory": factory, "thread": "cmsg_01Example", "model": "opus",
         "standing": kind == "lead", "state": "running", "last_seen": NOW, **extra}
    if lead_number is not None:
        a["lead_number"] = lead_number
    return a


def write_agents(root, agents):
    d = Path(root) / "status"
    d.mkdir(parents=True, exist_ok=True)
    (d / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": agents}))


