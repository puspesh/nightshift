"""Helpers for the change-path tests: run ns.py in-process, and build a made-up project and type.

The type and project values come from the T6 fixtures (tests/validate/t6_project.py),
so they are known to pass the validator. Everything here is made up.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "validate"))
import t6_project as t6  # noqa: E402

import ns  # noqa: E402
from nslib import records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"
SOURCE = {"repo": "example-owner/example-master", "commit": "0123abc"}


def run(root, role, *args, now=NOW):
    """Run one ns.py command. Returns (exit code, output dict)."""
    out = io.StringIO()
    argv = ["--root", str(root), "--role", role, "--now", now, *[str(a) for a in args]]
    with contextlib.redirect_stdout(out):
        code = ns.main(argv)
    return code, json.loads(out.getvalue())


def ok(root, role, *args, now=NOW):
    code, out = run(root, role, *args, now=now)
    assert code == 0, out
    return out


def write(path: Path, fields: dict | None = None, body: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(records.join_front_matter(fields or {}, body) if fields else body)
    return path


def block(rel: str, text: str) -> str:
    return f"```yaml path={rel}\n{text.rstrip(chr(10))}\n```\n"


def nightshift_yaml(**over) -> str:
    ns_cfg = copy.deepcopy(t6.NIGHTSHIFT)
    ns_cfg["factories"] = []
    ns_cfg["services"] = {"code_host": "example-host", "task_store": None}
    ns_cfg.update(over)
    return records.dump_yaml(ns_cfg)


def make_type(where: Path, **over) -> Path:
    """A factory type folder, as it would sit in the master repo's types/<type>/."""
    tdef = copy.deepcopy(t6.DEV_TYPE)
    tdef["setup"] = {"trigger:schedule": [{"id": "morning-run", "text": "Allow the morning run.",
                                           "done_check": "The run shows in the schedule list."}],
                     "tool:code": [{"id": "code-sign-in", "text": "Sign in to the code tool once.",
                                    "done_check": "A read through the tool works."}],
                     "tool:unused": [{"id": "never-raised", "text": "Not in tools, so never raised.",
                                      "done_check": "-"}]}
    tdef.update(over)
    where.mkdir(parents=True, exist_ok=True)
    (where / "roles").mkdir(exist_ok=True)
    (where / "type.yaml").write_text(records.dump_yaml(tdef))
    (where / "registry.yaml").write_text(records.dump_yaml(copy.deepcopy(t6.DEV_REGISTRY)))
    (where / "principles.md").write_text("# Dev principles\n\n- D1: Plans in the repo.\n- D2: Docs in the same PR.\n")
    (where / "roles" / "lead.md").write_text("# Lead\n")
    (where / "roles" / "worker.md").write_text("# Worker\n")
    return where


def validate(root, cid):
    return run(root, "validator", "config", "validate", "--all", "--change", cid, "--write-into-change")


def approve(root, cid, change_hash, factory=None):
    """The owner approves a change on a card: request, number, approval event (orchestrator writes all)."""
    req = write(Path(root).parent / f"req-{cid}.md", {
        "short": "Approve a change", "kind": "approval", "factory": factory, "what": f"Apply change {cid}",
        "why": "The owner asked for it", "urgency": "today", "deadline": None, "safe_default": "not applied",
        "blocks": [], "for": "change", "hash": change_hash, "evidence": [f"changes/{cid}.md"],
        "undo": "a new change back", "expires_at": "2027-01-06T10:00:00Z"})
    rid = ok(root, "orchestrator", "record", "write", "request", "--from", req)["id"]
    ok(root, "orchestrator", "number", "give", "R", "--for", rid, "--hash", change_hash)
    args = ["ledger", "append", "approval", "--source", "card:cmsg_01ExampleCard", "--hash", change_hash,
            "--set", f"request={rid}", "--set", "for=change", "--set", "approved_by=owner", "--set", "option=Approve"]
    if factory:
        args += ["--factory", factory]
    return ok(root, "orchestrator", *args)["id"], rid


def todo_request(root, topic, factory=None):
    req = write(Path(root).parent / f"todo-{topic.replace(':', '_')}.md", {
        "short": "Setup step", "kind": "todo", "factory": factory, "topic": topic, "what": topic,
        "why": "Setup", "urgency": "today", "deadline": None, "safe_default": "setup incomplete",
        "blocks": [], "useful_until": "2027-01-30T10:00:00Z"})
    return ok(root, "orchestrator", "record", "write", "request", "--from", req)["id"]


def drive(root, cid, factory=None, lead_threads=None):
    """Answer every waiting step the way the orchestrator would, until the change is applied."""
    for _ in range(20):
        out = ok(root, "orchestrator", "change", "apply", cid)
        if out["applied"]:
            return out
        w = out["waiting_on"]
        if w["step"] == "agents":
            for role in w["left"]:
                args = ["agents", "set", role, "--thread", "cmsg_01Example" + role.replace("-", ""),
                        "--model", "opus"]
                if role not in ("orchestrator", "steward"):
                    args += ["--factory", factory, "--kind", "lead"]
                ok(root, "orchestrator", *args)
        elif w["step"] == "todos":
            for topic in w["left"]:
                todo_request(root, topic, factory)
        else:
            ok(root, "orchestrator", "change", "apply", cid, "--did", w["step"])
    raise AssertionError("change never applied")
