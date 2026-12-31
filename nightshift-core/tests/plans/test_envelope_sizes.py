"""Odd size cells ask the owner (plan core-follow-ups-4 v1, T3; acceptance check 4, decision D3).

A size cell that isn't exactly S, M or L shows no size, so ``plans.beyond_envelope`` counts it as
beyond the envelope, whether or not the factory sets ``largest_plan``. The gate is run through
``tasks from-plan`` in an automatic factory with a fake task store that doesn't check sizes: an odd
cell must stop the call before the store creates anything.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ns  # noqa: E402
from nslib import adapters, plans, records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"
FACTORY = "acme"
SLUG = "launch-post"
ODD = ["XL", "l", "**L**", "L (big)", ""]
BASE_ENVELOPE = {"threads_at_once": 2, "threads_per_day": 4, "review_rounds": 2, "deadline": "8h"}

# A task store with no size check and no gate of its own: it records each call and creates every row.
FAKE_ADAPTER = '''
import json
from pathlib import Path


def cli(argv, ctx):
    calls = Path(ctx.root) / "fake-store-calls.json"
    seen = json.loads(calls.read_text()) if calls.is_file() else []
    seen.append(argv)
    calls.write_text(json.dumps(seen))
    slug, version = argv[argv.index("--slug") + 1], argv[argv.index("--version") + 1]
    return {"created": [f"{slug}/v{version}/T1", f"{slug}/v{version}/T2"], "carried": [], "paused": [],
            "superseded": [], "unchanged": False}
'''


def work_plan(size2: str) -> str:
    return (f"---\nplan: {SLUG}\nversion: 1\n---\n\n# Work plan\n\n## Tasks\n\n"
            "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
            "| T1 | Draft the post | build | posts/launch.md | | post reads well | S |\n"
            f"| T2 | Review the post | review | | T1 | reviewer passes | {size2} |\n\n"
            "## Envelope\n\n| threads_at_once | threads_in_total | review_rounds | deadline |\n|---|---|---|---|\n"
            "| 2 | 3 | 2 | 6h |\n")


@pytest.fixture
def project(ns_root, capsys, tmp_path, monkeypatch):
    """project(size, largest_plan) -> (exit code, JSON, store calls) for tasks from-plan on that plan."""
    base = tmp_path / "more-adapters"
    folder = base / "task_store" / "fakestore"
    folder.mkdir(parents=True)
    (folder / "adapter.py").write_text(FAKE_ADAPTER)
    (folder / "adapter.yaml").write_text(records.dump_yaml({
        "adapter": "fakestore", "role": "task_store", "version": "0.1",
        "summary": "A made-up task store for tests, with no size check.",
        "operations": ["create", "update", "close", "list", "get"]}))
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [base / role] + real(role))

    def _run(size, largest_plan=None):
        root = ns_root
        envelope = dict(BASE_ENVELOPE, **({"largest_plan": largest_plan} if largest_plan else {}))
        (root / "nightshift.yaml").write_text(records.dump_yaml({
            "skill": "nightshift-core 0.1", "time_zone": "UTC", "services": {"task_store": "fakestore"},
            "threads_max": 6, "factories": [FACTORY]}))
        tdir = root / "factories" / FACTORY / "type"
        tdir.mkdir(parents=True)
        (tdir / "type.yaml").write_text(records.dump_yaml({
            "type": "texttype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
            "services": {"required": ["task_store"], "optional": []}, "lifetime": "always-on", "mode": "automatic",
            "envelope": envelope,
            "plan_home": {"where": "project_files", "path": "factories/{factory}/plans/{slug}/", "approved_by": "card"},
            "registry": "registry.yaml", "tools": {"tasks": {"role": "task_store"}},
            "agents": {"editor": {"kind": "lead", "lifetime": "persistent", "tools": ["tasks"]}},
            "actions": {}, "triggers": [{"kind": "request"}]}))
        (tdir / "registry.yaml").write_text(records.dump_yaml({}))
        (root / "factories" / FACTORY / "factory.yaml").write_text(records.dump_yaml({"factory": FACTORY}))
        (root / "status").mkdir()
        (root / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": [
            {"role": "editor", "kind": "lead", "factory": FACTORY, "thread": "cmsg_01Example", "model": "opus",
             "standing": True, "state": "running", "last_seen": NOW, "lead_number": 1}]}))
        frozen = root / "factories" / FACTORY / "plans" / SLUG / "v1"
        frozen.mkdir(parents=True)
        (frozen / "design.md").write_text(f"---\nplan: {SLUG}\nversion: 1\nfactory: {FACTORY}\n---\n\n# Plan\n")
        (frozen / "work-plan.md").write_text(work_plan(size))
        (frozen / "decisions.md").write_text("# Decisions\n")
        code = ns.main(["--root", str(root), "--role", "editor", "--now", NOW, "tasks", "from-plan",
                        "--factory", FACTORY, "--plan", str(frozen / "work-plan.md"), "--slug", SLUG,
                        "--version", "1", "--lead-number", "1"])
        out = json.loads(capsys.readouterr().out)
        calls_file = root / "fake-store-calls.json"
        return code, out, json.loads(calls_file.read_text()) if calls_file.is_file() else []

    return _run


@pytest.mark.parametrize("largest_plan", ["L", None])
@pytest.mark.parametrize("size", ODD)
def test_an_odd_size_cell_asks_the_owner_and_creates_nothing(project, size, largest_plan):
    code, out, calls = project(size, largest_plan)
    assert code == 3, out
    assert f"task T2 has size {size!r}, which isn't S, M or L" in out["approval_needed"]
    assert calls == []  # refused before the store was called: no task created


@pytest.mark.parametrize("largest_plan", ["L", None])
def test_good_sizes_inside_the_envelope_still_run(project, largest_plan):
    code, out, calls = project("M", largest_plan)
    assert code == 0, out
    assert out["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"] and len(calls) == 1


def test_the_over_largest_plan_message_stays_for_good_sizes(project):
    code, out, calls = project("L", "M")
    assert code == 3 and calls == []
    assert out["approval_needed"] == ["a task of size L is over the factory's largest_plan M"]


def test_beyond_envelope_on_its_own():
    env = {"threads_at_once": "1", "threads_in_total": "1", "review_rounds": "1", "deadline": "1h"}
    rows = [{"id": "T1", "size": "S"}, {"id": "T2", "size": " M "}, {"id": "T3", "size": "XL"}, {"id": "T4"}]
    assert plans.beyond_envelope(env, rows, {}) == ["task T3 has size 'XL', which isn't S, M or L",
                                                    "task T4 has size '', which isn't S, M or L"]
    assert plans.beyond_envelope(env, rows[:2], {"largest_plan": "S"}) == [
        "a task of size M is over the factory's largest_plan S"]
