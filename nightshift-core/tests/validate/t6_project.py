"""A small valid project with two factories, built in a temp folder, for the T6 tests.

Every test starts from ``good_project`` and changes one thing, so each
validator rule has one passing and one failing case. Values are made up.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from nslib.hashing import digest_tree


def dump(value, indent: int = 0) -> str:
    """Block YAML in the docs/formats.md subset (strings always quoted)."""
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = []
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{pad}{k}:\n{dump(v, indent + 2)}")
            else:
                lines.append(f"{pad}{k}: {scalar(v)}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return "[]"
        lines = []
        for v in value:
            if isinstance(v, dict) and v:
                body = dump(v, indent + 2)
                lines.append(f"{pad}- {body.lstrip()}")
            elif isinstance(v, list) and v:
                lines.append(f"{pad}-\n{dump(v, indent + 2)}")
            else:
                lines.append(f"{pad}- {scalar(v)}")
        return "\n".join(lines)
    return pad + scalar(value)


def scalar(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (dict, list)):
        return "{}" if isinstance(v, dict) else "[]"
    return json.dumps(v)


NIGHTSHIFT = {
    "skill": "nightshift-core 0.1",
    "time_zone": "Europe/Lisbon",
    "repos": ["app"],
    "repo_settings": {"app": {"address": "acme/app", "visibility": "private"}},
    "services": {"code_host": "example-host", "task_store": "files"},
    "commit_author": {"name": "Example Owner", "email": "1234567+example-owner@users.noreply.github.com"},
    "threads_max": 6,
    "incident_slots": 1,
    "steward": "07:00",
    "daily_report": "09:00",
    "models": {"default": "opus", "reviewer": "fable"},
    "factories": ["dev", "content"],
}

DEV_TYPE = {
    "type": "devtype",
    "version": "0.1.0",
    "skill_major": 0,
    "description": "A made-up code type for tests.",
    "services": {"required": ["code_host"], "optional": ["task_store", "host"]},
    "mode": "hands-on",
    "lifetime": "always-on",
    "plan_home": {"where": "repo", "path": "docs/plans/{slug}/", "approved_by": "merge"},
    "principle_pack": "principles.md",
    "registry": "registry.yaml",
    "scope": {"app": ["**"]},
    "areas": [{"name": "main", "lead": "lead", "scope": {"app": ["**"]}}],
    "envelope": {"threads_at_once": 3, "threads_per_day": 12, "largest_plan": "L", "review_rounds": 2,
                 "deadline": "8h"},
    "approvals_waiting_max": 5,
    "asks_per_day": 5,
    "tools": {"code": {"role": "code_host"}},
    "agents": {
        "lead": {"kind": "lead", "role_file": "roles/lead.md", "lifetime": "persistent", "standing": True,
                 "tools": ["code"]},
        "coder": {"kind": "worker", "role_file": "roles/worker.md", "lifetime": "transitory", "max_at_once": 3,
                  "tools": ["code"]},
        "reviewer": {"kind": "reviewer", "lifetime": "transitory", "model": "different-from-worker",
                     "max_at_once": 1, "tools": ["code"]},
    },
    "actions": {"merge_code_pr": "approval", "env_var_change": "approval"},
    "triggers": [{"kind": "request"},
                 {"kind": "schedule", "cron": "CRON_TZ=Europe/Lisbon 0 6 * * *", "does": "tidy"}],
    "intake": [{"kind": "change-request", "from": ["owner", "orchestrator"], "needs": ["what"],
                "primary": True}],
    "targets": [],
    "provides": ["api-ready"],
}

CONTENT_TYPE = {
    "type": "texttype",
    "version": "0.1.0",
    "description": "A made-up content type for tests, with no repo.",
    "services": {"required": [], "optional": []},
    "mode": "hands-on",
    "lifetime": "always-on",
    "plan_home": {"where": "project_files", "path": "factories/{factory}/plans/{slug}/", "approved_by": "card"},
    "principle_pack": "principles.md",
    "registry": "registry.yaml",
    "scope": {"drive": ["Content/**"]},
    "areas": [{"name": "posts", "lead": "editor", "scope": {"drive": ["Content/**"]}}],
    "envelope": {"threads_at_once": 2},
    "tools": {"drive": {"connector": "docs_drive"}},
    "agents": {
        "editor": {"kind": "lead", "lifetime": "persistent", "tools": ["drive"]},
        "writer": {"kind": "worker", "lifetime": "transitory", "tools": ["drive"]},
        "checker": {"kind": "reviewer", "lifetime": "transitory", "model": "different-from-worker",
                    "tools": ["drive"]},
    },
    "actions": {"publish_post": "approval"},
    "triggers": [{"kind": "request"}],
    "intake": [{"kind": "post-idea", "from": ["owner"], "needs": ["topic"]}],
}

CONTENT_REGISTRY = {
    "publish_post": {
        "name": "publish_post", "version": 1, "summary": "Publish an approved post.",
        "through": {"connector": "social"}, "executor": {"who": ["owner", "lead"]},
        "pre_check": [{"id": "approved", "text": "The post is approved."}],
        "key": ["post_id"], "search": None,
        "verified_when": [{"id": "live", "text": "The post is live."}],
        "undo": {"text": "Delete the post."}, "checker": "reviewer", "release_kind": "post",
        "may_duplicate": True, "never_auto": False,
    }
}

DEV_REGISTRY = {"merge_code_pr": {"pre_check": [{"id": "docs-same-pr", "text": "Docs updated in the same PR."}]}}

PRINCIPLES = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n| P2 | Evidence first. |\n"


def good_spec() -> dict:
    return {
        "nightshift": copy.deepcopy(NIGHTSHIFT),
        "principles": PRINCIPLES,
        "factories": {
            "dev": {
                "type": copy.deepcopy(DEV_TYPE),
                "factory": {"factory": "dev", "asks_per_day": 3},
                "registry": copy.deepcopy(DEV_REGISTRY),
                "pack": "# Dev principles\n\n- D1: Plans in the repo.\n- D2: Docs in the same PR.\n",
                "roles": {"lead.md": "# Lead\n", "worker.md": "# Worker\n"},
            },
            "content": {
                "type": copy.deepcopy(CONTENT_TYPE),
                "factory": {"factory": "content"},
                "registry": copy.deepcopy(CONTENT_REGISTRY),
                "pack": "# Content principles\n\n- C1: Plain words.\n",
                "roles": {},
            },
        },
    }


def write_project(root: Path, spec: dict, lock: bool = True) -> Path:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "nightshift.yaml").write_text(dump(spec["nightshift"]) + "\n")
    (root / "principles.md").write_text(spec["principles"])
    for name, f in spec["factories"].items():
        fdir = root / "factories" / name
        tdir = fdir / "type"
        (tdir / "roles").mkdir(parents=True, exist_ok=True)
        (tdir / "type.yaml").write_text(dump(f["type"]) + "\n")
        (tdir / "registry.yaml").write_text(dump(f["registry"]) + "\n")
        (tdir / "principles.md").write_text(f["pack"])
        for rname, text in f["roles"].items():
            (tdir / "roles" / rname).write_text(text)
        (fdir / "factory.yaml").write_text(dump(f["factory"]) + "\n")
        if lock:
            write_lock(root, name, f.get("lock_extra"))
    return root


def write_lock(root: Path, name: str, extra: dict | None = None):
    fdir = Path(root) / "factories" / name
    t = (fdir / "type" / "type.yaml").read_text()
    from nslib.effective import parse_yaml
    tdef = parse_yaml(t)
    lock = {"type": tdef["type"], "version": tdef["version"],
            "source": {"repo": "example-owner/example-master", "commit": "0123abc"},
            "hash": digest_tree(fdir / "type"), "locked_at": "2026-12-30T10:00:00Z"}
    lock.update(extra or {})
    (fdir / "type.lock.yaml").write_text(dump(lock) + "\n")


def write_change(root: Path, change_id: str, files: dict, factory: str | None = "dev",
                 command: str = "/factory dev change") -> Path:
    from nslib.effective import files_to_body
    where = Path(root) / ("factories/" + factory if factory else "") / "changes"
    where.mkdir(parents=True, exist_ok=True)
    front = {"skill": "0.1.0", "written_at": "2026-12-30T10:00:00Z", "id": change_id, "short": "test change",
             "factory": factory, "command": command, "diff": "", "class": "loosen", "class_rule": "unlisted",
             "hash": "0" * 64, "status": "proposed", "steps": []}
    path = where / f"{change_id}.md"
    path.write_text("---\n" + dump(front) + "\n---\n\nA change for tests.\n\n" + files_to_body(files))
    return path
