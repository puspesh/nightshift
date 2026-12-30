"""plan freeze and plan check: plans approved on a card (docs/cli.md, "plan").

Acceptance checks 1, 2 and 6 of the card-plans plan. Each test builds a small
project folder: nightshift.yaml choosing the task files adapter, agents.json
with one lead, and a draft plan under factories/<factory>/plans/<slug>/.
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
from nslib import hashing, ids, records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"
FACTORY = "acme"
SLUG = "launch-post"

HEAD = "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
ROWS = [
    "| T1 | Draft the post | build | posts/launch.md | | post reads well | S |",
    "| T2 | Review the post | review | | T1 | reviewer passes | S |",
]


def agent(role, kind, factory=None, lead_number=None):
    a = {"role": role, "kind": kind, "factory": factory, "thread": "cmsg_01Example", "model": "opus",
         "standing": kind in ("lead", "orchestrator"), "state": "running", "last_seen": NOW}
    if lead_number is not None:
        a["lead_number"] = lead_number
    return a


def design(version=1, lead="acme-lead"):
    return (f"---\nplan: {SLUG}\nversion: {version}\nfactory: {FACTORY}\narea: core\nlead: {lead}\n---\n\n"
            "# Launch post\n\n## Goal and why\n\nTell people.\n")


def work_plan(version=1, rows=ROWS, head=HEAD):
    return (f"---\nplan: {SLUG}\nversion: {version}\n---\n\n# Work plan\n\n## Tasks\n\n"
            + head + "\n".join(rows) + "\n\n## Graph\n\n- Wave 1: T1\n")


TYPE = {
    "type": "contenttype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["task_store"], "optional": []}, "mode": "hands-on", "lifetime": "always-on",
    "registry": "registry.yaml", "tools": {"tasks": {"role": "task_store"}},
    "agents": {"acme-lead": {"kind": "lead", "lifetime": "persistent", "tools": ["tasks"]},
               "coder": {"kind": "worker", "lifetime": "transitory", "max_at_once": 3, "tools": ["tasks"]}},
    "actions": {}, "triggers": [{"kind": "request"}],
}


class Project:
    def __init__(self, root: Path, capsys):
        self.root, self.capsys = root, capsys
        (root / "nightshift.yaml").write_text(records.dump_yaml({
            "skill": "nightshift-core 0.1", "time_zone": "UTC", "services": {"task_store": "files"},
            "threads_max": 6, "factories": [FACTORY]}))
        tdir = root / "factories" / FACTORY / "type"
        tdir.mkdir(parents=True)
        (tdir / "type.yaml").write_text(records.dump_yaml(TYPE))
        (tdir / "registry.yaml").write_text(records.dump_yaml({}))
        (root / "factories" / FACTORY / "factory.yaml").write_text(records.dump_yaml({"factory": FACTORY}))
        (root / "status").mkdir()
        (root / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": [
            agent("orchestrator", "orchestrator", None, 1),
            agent("acme-lead", "lead", FACTORY, 1),
            agent("other-lead", "lead", "example-site", 1),
            agent("coder-1", "worker", FACTORY),
        ]}))
        self.draft = root / "factories" / FACTORY / "plans" / SLUG
        self.draft.mkdir(parents=True)

    def write_draft(self, design_text=None, work_text=None, decisions="# Decisions\n\nNone yet.\n"):
        (self.draft / "design.md").write_text(design_text if design_text is not None else design())
        (self.draft / "work-plan.md").write_text(work_text if work_text is not None else work_plan())
        if decisions is not None:
            (self.draft / "decisions.md").write_text(decisions)

    def run(self, *argv, role="acme-lead"):
        code = ns.main(["--root", str(self.root), "--role", role, "--now", NOW, *argv])
        return code, json.loads(self.capsys.readouterr().out)

    def freeze(self, role="acme-lead", n=1):
        return self.run("plan", "freeze", "--factory", FACTORY, "--slug", SLUG, "--lead-number", str(n), role=role)

    def request(self, hashes, version=1, **extra):
        rid = ids.new_id("acme-lead")
        fields = {"id": rid, "kind": "approval", "for": "plan", "factory": FACTORY, "plan": f"{SLUG}/v{version}",
                  "hashes": hashes, **extra}
        d = self.root / "requests"
        d.mkdir(exist_ok=True)
        (d / f"{rid}.md").write_text(records.join_front_matter(fields, "## Details\n"))
        return rid

    def check(self, rid, version=1, role="orchestrator"):
        return self.run("plan", "check", "--factory", FACTORY, "--slug", SLUG, "--version", str(version),
                        "--request", rid, role=role)


@pytest.fixture
def project(ns_root, capsys):
    return Project(ns_root, capsys)


# --------------------------------------------------------------------------
# Acceptance check 1: plan freeze

def test_freeze_copies_three_files_and_prints_both_hashes(project):
    project.write_draft()
    code, out = project.freeze()
    assert code == 0, out
    v1 = project.draft / "v1"
    assert sorted(p.name for p in v1.iterdir()) == ["decisions.md", "design.md", "work-plan.md"]
    for name in ("design.md", "work-plan.md", "decisions.md"):
        assert (v1 / name).read_bytes() == (project.draft / name).read_bytes()
    assert out["path"] == f"factories/{FACTORY}/plans/{SLUG}/v1" and out["plan"] == f"{SLUG}/v1"
    assert out["hashes"] == [
        {"effect": "design", "hash": hashing.digest_file(v1 / "design.md")},
        {"effect": "work-plan", "hash": hashing.digest_file(v1 / "work-plan.md")},
    ]
    assert not [p for p in project.draft.iterdir() if p.name.startswith(".")]  # no temporary folder left


def test_freeze_refuses_an_existing_version(project):
    project.write_draft()
    assert project.freeze()[0] == 0
    before = (project.draft / "v1" / "design.md").read_bytes()
    project.write_draft(design_text=design() + "\nEdited after the freeze.\n")
    code, out = project.freeze()
    assert code == 3 and out["error"]["code"] == "refused" and "never rewritten" in out["error"]["message"]
    assert (project.draft / "v1" / "design.md").read_bytes() == before


def test_freeze_makes_the_next_version_beside_the_first(project):
    project.write_draft()
    assert project.freeze()[0] == 0
    project.write_draft(design_text=design(2), work_text=work_plan(2))
    code, out = project.freeze()
    assert code == 0 and out["version"] == 2 and (project.draft / "v1").is_dir() and (project.draft / "v2").is_dir()


def test_freeze_refuses_a_version_mismatch(project):
    project.write_draft(work_text=work_plan(2))
    code, out = project.freeze()
    assert code == 1 and "version" in out["error"]["message"]
    assert not (project.draft / "v1").exists() and not (project.draft / "v2").exists()


def test_freeze_refuses_a_missing_version(project):
    project.write_draft(design_text="---\nplan: launch-post\n---\n\n# Plan\n")
    code, out = project.freeze()
    assert code == 1 and "version" in out["error"]["message"]


@pytest.mark.parametrize("rows, head", [
    (["| T1 | Draft | build | posts/a.md | T9 | ok | S |"], HEAD),          # depends on a missing row
    (["| T1 | Draft | painting | posts/a.md | | ok | S |"], HEAD),          # unknown kind
    (["| T1 | Draft | build | posts/a.md | | ok | S |"], "| id | title |\n|---|---|\n"),  # no task table
])
def test_freeze_refuses_a_broken_task_table(project, rows, head):
    project.write_draft(work_text=work_plan(rows=rows, head=head))
    code, out = project.freeze()
    assert code == 1 and out["error"]["code"] == "check_failed" and out["findings"]
    assert not (project.draft / "v1").exists()


@pytest.mark.parametrize("role", ["coder-1", "other-lead", "orchestrator"])
def test_freeze_refuses_any_role_but_the_factorys_lead(project, role):
    project.write_draft()
    code, out = project.freeze(role=role)
    assert code == 3 and not (project.draft / "v1").exists()


def test_freeze_refuses_a_stale_lead_number(project):
    project.write_draft()
    code, out = project.freeze(n=2)
    assert code == 3 and "stale lead number" in out["error"]["message"]


def test_freeze_refuses_another_lead_named_in_the_plan(project):
    project.write_draft(design_text=design(lead="someone-else"))
    code, _ = project.freeze()
    assert code == 3 and not (project.draft / "v1").exists()


def test_freeze_needs_all_three_files(project):
    project.write_draft(decisions=None)
    code, out = project.freeze()
    assert code == 4 and "decisions.md" in out["error"]["message"]


def test_freeze_refuses_a_bad_slug(project):
    code, out = project.run("plan", "freeze", "--factory", FACTORY, "--slug", "../x", "--lead-number", "1")
    assert code == 2


# --------------------------------------------------------------------------
# Acceptance check 2: plan check

def frozen(project):
    project.write_draft()
    code, out = project.freeze()
    assert code == 0
    return out["hashes"]


def test_check_passes_for_unchanged_files(project):
    rid = project.request(frozen(project))
    code, out = project.check(rid)
    assert code == 0 and out["matches"] is True and out["plan"] == f"{SLUG}/v1"


@pytest.mark.parametrize("name", ["design.md", "work-plan.md"])
def test_check_fails_naming_a_changed_file(project, name):
    rid = project.request(frozen(project))
    p = project.draft / "v1" / name
    p.write_text(p.read_text() + "\nA late edit.\n")
    code, out = project.check(rid)
    assert code == 1 and out["matches"] is False
    assert [c["file"] for c in out["changed"]] == [name] and name in out["error"]["message"]


def test_check_ignores_a_change_to_decisions(project):
    rid = project.request(frozen(project))
    p = project.draft / "v1" / "decisions.md"
    p.write_text(p.read_text() + "\n## D9: logged while the card waits\n")
    assert project.check(rid)[0] == 0


def test_check_ignores_line_ending_changes(project):
    rid = project.request(frozen(project))
    p = project.draft / "v1" / "design.md"
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert project.check(rid)[0] == 0  # the one hash normalizes line endings


def test_check_fails_when_the_request_lacks_a_hash(project):
    hashes = frozen(project)
    rid = project.request([h for h in hashes if h["effect"] == "design"])
    code, out = project.check(rid)
    assert code == 1 and [c["file"] for c in out["changed"]] == ["work-plan.md"]


def test_check_refuses_a_request_not_for_this_plan(project):
    hashes = frozen(project)
    assert project.check(project.request(hashes, **{"for": "effect"}))[0] == 3
    assert project.check(project.request(hashes, plan="other/v1"))[0] == 3


def test_check_not_found(project):
    hashes = frozen(project)
    assert project.check(ids.new_id("acme-lead"))[0] == 4          # no such request
    assert project.check(project.request(hashes, version=2), version=2)[0] == 4  # no v2/


# --------------------------------------------------------------------------
# Acceptance check 6: ns.py routes the two subcommands; plan graph is still stage 2

def test_plan_graph_still_exits_9(project):
    code, out = project.run("plan", "graph", "--factory", FACTORY)
    assert code == 9 and out["error"]["code"] == "not_enabled"


def test_unknown_plan_subcommand_is_a_usage_error(project):
    assert project.run("plan", "freeze")[0] == 2  # missing options
