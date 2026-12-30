"""A made-up two-factory project for the end and remove tests (factory-end T2).

dev (the T6 code type) has open tasks, an open request, a pending check, a schedule that is on, a tool
grant, an active announcement, a context doc and its lead's checkpoint; content (the T6 text type) has a
task that waits on one of dev's. Everything here is made up.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "validate"))
import t6_project as t6  # noqa: E402

import copy  # noqa: E402

from apply_helpers import (NOW, SOURCE, approve, block, drive, make_type, nightshift_yaml, ok,  # noqa: E402
                           run, validate, write)
from nslib import ledger, records  # noqa: E402

DEV_TASKS = ("api/v1/T1", "api/v1/T2")
CONTENT_TASK = "posts/v1/T1"


def lead_number(root, role) -> int:
    return next(a["lead_number"] for a in records.load_agents(root) if a["role"] == role)


def task(root, role, factory, tid, depends=(), link=None):
    body = write(Path(root).parent / f"task-{tid.replace('/', '_')}.md",
                 {"id": tid, "title": f"Made-up task {tid}", "kind": "task", "depends": list(depends),
                  "done_when": "made-up check passes"},
                 "A made-up task.\n")
    ok(root, role, "tasks", "create", "--factory", factory, "--lead-number", lead_number(root, role),
       "--from", body)
    if link:
        ok(root, role, "tasks", "link", tid, "--factory", factory, "--lead-number", lead_number(root, role),
           "--waits-on", link)


PRINCIPLES = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n| P2 | Evidence first. |\n"


def text_type(where: Path) -> Path:
    """The T6 text type as a master-repo type folder."""
    where.mkdir(parents=True, exist_ok=True)
    (where / "roles").mkdir(exist_ok=True)
    (where / "type.yaml").write_text(records.dump_yaml(copy.deepcopy(t6.CONTENT_TYPE)))
    (where / "registry.yaml").write_text(records.dump_yaml(copy.deepcopy(t6.CONTENT_REGISTRY)))
    (where / "principles.md").write_text("# Content principles\n\n- C1: Plain words.\n")
    return where


def add_factory(root, files, name, tdir, factory_yaml):
    req = write(files.parent / f"new-{name}.md", {"command": f"/factory new {tdir.name}", "short": f"New {name}",
                                                  "type_from": str(tdir), "type_source": SOURCE},
                block(f"factories/{name}/factory.yaml", factory_yaml))
    out = ok(root, "orchestrator", "change", "propose", "--factory", name, "--from", req)
    assert validate(root, out["id"])[0] == 0, validate(root, out["id"])[1]
    approve(root, out["id"], out["hash"])
    drive(root, out["id"], factory=name)


def build(tmp_path, *, dev_factory="factory: dev\nasks_per_day: 3\n", link=True, depends=True) -> Path:
    """The project through the change path, and everything dev holds."""
    files = tmp_path / "project-files"
    files.mkdir()
    (files / "principles.md").write_text(PRINCIPLES)
    root = files / "nightshift"
    body = write(tmp_path / "init.md", {"short": "Set up nightshift"},
                 block("nightshift.yaml", nightshift_yaml(services={"code_host": "example-host",
                                                                    "task_store": "files"}))
                 + "\n" + block("principles.md", PRINCIPLES))
    out = ok(root, "orchestrator", "init", "--from", body)
    validate(root, out["change"])
    approve(root, out["change"], out["hash"])
    drive(root, out["change"])
    add_factory(root, files, "dev", make_type(tmp_path / "master" / "types" / "devtype"), dev_factory)
    add_factory(root, files, "content", text_type(tmp_path / "master" / "types" / "texttype"),
                "factory: content\n")
    # dev's two open tasks; content's task waits on the first.
    task(root, "lead", "dev", DEV_TASKS[0])
    task(root, "lead", "dev", DEV_TASKS[1])
    task(root, "editor", "content", CONTENT_TASK, depends=["dev:api-ready"] if depends else [],
         link=f"dev:{DEV_TASKS[0]}" if link else None)
    # An open to-do request of dev's.
    req = write(tmp_path / "req-dev.md", {
        "short": "Check the staging host", "kind": "todo", "factory": "dev", "topic": "dev:staging-check",
        "what": "Check the staging host", "why": "Made up", "urgency": "today", "deadline": None,
        "safe_default": "left as it is", "blocks": [], "useful_until": "2027-01-30T10:00:00Z"})
    ok(root, "orchestrator", "record", "write", "request", "--from", req)
    pending_check(root)
    # An active announcement to dev, a context doc and the lead's checkpoint.
    ok(root, "orchestrator", "announce", "send", "--audience", "factory:dev", "--text", "Merges wait a day.",
       "--why", "Made up", "--urgency", "normal", "--expires", "2027-01-02T10:00:00Z")
    (root / "factories" / "dev" / "context").mkdir(exist_ok=True)
    (root / "factories" / "dev" / "context" / "notes.md").write_text("# Notes\n")
    (root / "agents" / "lead").mkdir(parents=True, exist_ok=True)
    (root / "agents" / "lead" / "state.md").write_text("# Lead checkpoint\n")
    return root


def pending_check(root):
    """An intent and its done for dev, with no check yet: the effect waits for a check."""
    from types import SimpleNamespace
    ctx = SimpleNamespace(root=Path(root), role="lead", run=None, command="effect", now=records.parse_time(NOW))
    intent = ledger.append(ctx, "intent", factory="dev", source="file:factories/dev/factory.yaml", hash="a" * 64,
                           fields={"effect_type": "merge_code_pr", "effect_key": "pr=7,repo=app",
                                   "approval": "a made-up approval"})
    eid = intent[0] if isinstance(intent, tuple) else intent["id"]
    ledger.append(ctx, "done", factory="dev", source="file:factories/dev/factory.yaml", hash="a" * 64,
                  fields={"effect": eid, "effect_id": eid, "effect_type": "merge_code_pr",
                          "effect_key": "pr=7,repo=app", "evidence": ["a made-up merge"]})
    return eid


def propose_end(root, tmp_path, name="dev", **front):
    req = write(tmp_path / f"end-{name}.md", {"command": f"/factory {name} end", "short": f"End {name}", **front})
    return run(root, "orchestrator", "change", "propose", "--factory", name, "--from", req)


def propose_remove(root, tmp_path):
    req = write(tmp_path / "remove.md", {"command": "/factory remove", "short": "Remove nightshift"})
    return run(root, "orchestrator", "change", "propose", "--project", "--from", req)


def schedules_on(root) -> list[dict]:
    return [s for s in records.read_json(root / "status" / "schedules.json")["schedules"] if s.get("on")]
