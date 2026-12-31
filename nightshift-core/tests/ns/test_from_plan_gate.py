"""The card plan approval gate runs in the core, before any task store adapter (core-follow-ups, check 1).

``tasks from-plan`` on a frozen card plan that needs the owner's approval (card-plans D2) is refused by
ns.py itself, so a task store adapter with no gate of its own never sees the call. With a matching
approval the adapter runs, and the gate's fields (``approval_needed``, ``approval``) join its result.
A plan approved by merge (outside the factory's plans folder) passes straight to the adapter.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import ns
from nslib import adapters, ledger, plans, records

NOW = "2026-12-30T10:00:00Z"
ADAPTER_DIR = Path(__file__).resolve().parents[2] / "adapters" / "task_store" / "files"
FACTORY = "acme"
SLUG = "launch-post"
ENVELOPE = {"threads_at_once": 2, "threads_per_day": 4, "review_rounds": 2, "deadline": "8h", "largest_plan": "M"}
TYPE = {
    "type": "texttype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["task_store"], "optional": []}, "lifetime": "always-on", "envelope": ENVELOPE,
    "plan_home": {"where": "project_files", "path": "factories/{factory}/plans/{slug}/", "approved_by": "card"},
    "registry": "registry.yaml", "tools": {"tasks": {"role": "task_store"}},
    "agents": {"editor": {"kind": "lead", "lifetime": "persistent", "tools": ["tasks"]}},
    "actions": {}, "triggers": [{"kind": "request"}],
}
WORK_PLAN = (f"---\nplan: {SLUG}\nversion: 1\n---\n\n# Work plan\n\n## Tasks\n\n"
             "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
             "| T1 | Draft the post | build | posts/launch.md | | post reads well | S |\n"
             "| T2 | Review the post | review | | T1 | reviewer passes | S |\n\n"
             "## Envelope\n\n| threads_at_once | threads_in_total | review_rounds | deadline |\n|---|---|---|---|\n"
             "| 2 | 3 | 2 | 6h |\n")

# A second task store with no gate of its own: it records each call and creates what it is asked to.
FAKE_ADAPTER = '''
import json
from pathlib import Path


def cli(argv, ctx):
    calls = Path(ctx.root) / "fake-store-calls.json"
    seen = json.loads(calls.read_text()) if calls.is_file() else []
    seen.append(argv)
    calls.write_text(json.dumps(seen))
    if argv[0] == "from-plan":
        slug = argv[argv.index("--slug") + 1]
        version = argv[argv.index("--version") + 1]
        return {"created": [f"{slug}/v{version}/T1", f"{slug}/v{version}/T2"], "carried": [], "paused": [],
                "superseded": [], "unchanged": False}
    return {}
'''


@pytest.fixture
def fake_store(tmp_path, monkeypatch):
    """Install the fake adapter where ns.py looks for task store adapters."""
    base = tmp_path / "more-adapters"
    folder = base / "task_store" / "fakestore"
    folder.mkdir(parents=True)
    (folder / "adapter.py").write_text(FAKE_ADAPTER)
    (folder / "adapter.yaml").write_text(records.dump_yaml({
        "adapter": "fakestore", "role": "task_store", "version": "0.1",
        "summary": "A made-up task store for tests, with no gate.",
        "operations": ["create", "update", "close", "list", "get"]}))
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [base / role] + real(role))
    return folder


class Project:
    def __init__(self, root: Path, capsys, mode: str, store: str = "fakestore"):
        self.root, self.capsys = root, capsys
        (root / "nightshift.yaml").write_text(records.dump_yaml({
            "skill": "nightshift-core 0.1", "time_zone": "UTC", "services": {"task_store": store},
            "threads_max": 6, "factories": [FACTORY]}))
        tdir = root / "factories" / FACTORY / "type"
        tdir.mkdir(parents=True)
        (tdir / "type.yaml").write_text(records.dump_yaml({**TYPE, "mode": mode}))
        (tdir / "registry.yaml").write_text(records.dump_yaml({}))
        (root / "factories" / FACTORY / "factory.yaml").write_text(records.dump_yaml({"factory": FACTORY}))
        (root / "status").mkdir()
        (root / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": [
            {"role": "orchestrator", "kind": "orchestrator", "factory": None, "thread": "cmsg_01Example",
             "model": "opus", "standing": True, "state": "running", "last_seen": NOW, "lead_number": 1},
            {"role": "editor", "kind": "lead", "factory": FACTORY, "thread": "cmsg_01Example", "model": "opus",
             "standing": True, "state": "running", "last_seen": NOW, "lead_number": 1}]}))
        # The frozen copy, as plan freeze makes it (written here: the fake store has no table parser).
        self.frozen = root / "factories" / FACTORY / "plans" / SLUG / "v1"
        self.frozen.mkdir(parents=True)
        (self.frozen / "design.md").write_text(f"---\nplan: {SLUG}\nversion: 1\nfactory: {FACTORY}\n---\n\n# Plan\n")
        (self.frozen / "work-plan.md").write_text(WORK_PLAN)
        (self.frozen / "decisions.md").write_text("# Decisions\n")
        self.hashes = plans.file_hashes(self.frozen)

    def from_plan(self, plan: Path | None = None):
        plan = plan or self.frozen / "work-plan.md"
        code = ns.main(["--root", str(self.root), "--role", "editor", "--now", NOW, "tasks", "from-plan",
                        "--factory", FACTORY, "--plan", str(plan), "--slug", SLUG, "--version", "1",
                        "--lead-number", "1"])
        return code, json.loads(self.capsys.readouterr().out)

    def calls(self) -> list:
        p = self.root / "fake-store-calls.json"
        return json.loads(p.read_text()) if p.is_file() else []

    def approve(self, hashes=None) -> str:
        ctx = records.make_ctx(self.root, role="orchestrator", now=records.parse_time(NOW))
        hashes = hashes or self.hashes
        eid, _ = ledger.append(ctx, "approval", factory=FACTORY, source="card:cmsg_01Example",
                               hash=hashes[-1]["hash"],
                               fields={"request": "editor-20261230T090000Z-abcd", "for": "plan",
                                       "approved_by": "owner", "hashes": hashes})
        return eid


@pytest.fixture
def make(ns_root, capsys, fake_store):
    return lambda mode="hands-on": Project(ns_root, capsys, mode)


def test_a_store_with_no_gate_never_sees_a_plan_that_needs_approval(make):
    p = make("hands-on")
    code, out = p.from_plan()
    assert code == 3, out
    assert "needs the owner's approval" in out["error"]["message"]
    assert any("mode is hands-on" in r for r in out["approval_needed"])
    assert p.calls() == []  # refused before the adapter was called


def test_with_a_matching_approval_the_store_runs_and_the_gate_fields_join_its_result(make):
    p = make("hands-on")
    eid = p.approve()
    code, out = p.from_plan()
    assert code == 0, out
    assert out["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"]
    assert out["approval"] == eid and out["approval_needed"]
    assert len(p.calls()) == 1 and p.calls()[0][0] == "from-plan"


def test_an_approval_of_other_hashes_doesnt_open_it(make):
    p = make("hands-on")
    p.approve([{"effect": "design", "hash": "0" * 64}, {"effect": "work-plan", "hash": "1" * 64}])
    code, out = p.from_plan()
    assert code == 3 and p.calls() == [], out


def test_automatic_inside_the_envelope_runs_with_no_approval(make):
    p = make("automatic")
    code, out = p.from_plan()
    assert code == 0, out
    assert out["approval_needed"] == [] and out["approval"] is None and len(p.calls()) == 1


def test_a_task_over_the_largest_plan_size_needs_approval(make):
    """The core reads the task sizes itself, so the envelope check doesn't depend on the adapter."""
    p = make("automatic")
    text = (p.frozen / "work-plan.md").read_text().replace("| reviewer passes | S |", "| reviewer passes | L |")
    (p.frozen / "work-plan.md").write_text(text)
    code, out = p.from_plan()
    assert code == 3 and any("size L is over" in r for r in out["approval_needed"]), out
    assert p.calls() == []


def test_the_draft_is_refused_only_its_frozen_copy_starts(make):
    p = make("automatic")
    draft = p.frozen.parent / "work-plan.md"
    draft.write_text(WORK_PLAN)
    code, out = p.from_plan(draft)
    assert code == 3 and "frozen copy" in out["error"]["message"], out
    assert p.calls() == []


def test_a_plan_outside_the_plans_folder_goes_straight_to_the_store(make, tmp_path):
    p = make("hands-on")
    merged = tmp_path / "repo" / "docs" / "plans" / SLUG / "work-plan.md"
    merged.parent.mkdir(parents=True)
    merged.write_text(WORK_PLAN)
    code, out = p.from_plan(merged)
    assert code == 0, out
    assert "approval_needed" not in out and len(p.calls()) == 1


def test_the_reader_takes_only_the_table_under_tasks():
    rows = plans.read_task_table(WORK_PLAN)
    assert [(r["id"], r["size"]) for r in rows] == [("T1", "S"), ("T2", "S")]
    assert plans.read_task_table("# no table\n") is None
    decoy = "## Notes\n\n| id | size |\n|---|---|\n| T9 | S |\n\n"
    assert plans.read_task_table(decoy) is None
    assert plans.read_task_table(decoy + WORK_PLAN) == rows


# --------------------------------------------------------------------------
# It fails closed: what the core can't read never reaches the store


def run(p, *args):
    code = ns.main(["--root", str(p.root), "--role", "editor", "--now", NOW, "tasks", "from-plan", *args])
    return code, json.loads(p.capsys.readouterr().out)


def plan_args(p, **drop):
    args = {"--factory": FACTORY, "--plan": str(p.frozen / "work-plan.md"), "--slug": SLUG, "--version": "1",
            "--lead-number": "1"}
    return [x for k, v in args.items() if k not in drop for x in (k, v)]


@pytest.mark.parametrize("missing", ["--factory", "--plan", "--slug", "--version"])
def test_a_missing_argument_stops_it_before_the_store(make, missing):
    p = make("hands-on")
    code, out = run(p, *plan_args(p, **{missing: True}))
    assert code == 2 and missing in out["error"]["message"], out
    assert p.calls() == []


def test_without_factory_a_card_plan_never_reaches_the_store(make):
    """The files store takes the factory from the caller's agent record; the gate can't, so it stops."""
    p = make("hands-on")
    code, out = run(p, "--plan", str(p.frozen / "work-plan.md"), "--slug", SLUG, "--version", "1",
                    "--lead-number", "1")
    assert code == 2 and p.calls() == [], out


def test_an_unreadable_version_stops_it_before_the_store(make):
    p = make("hands-on")
    code, out = run(p, *plan_args(p, **{"--version": True}), "--version", "one")
    assert code == 2 and "whole number" in out["error"]["message"] and p.calls() == [], out


def test_a_missing_plan_file_stops_it_before_the_store(make):
    p = make("automatic")
    code, out = run(p, "--factory", FACTORY, "--plan", str(p.frozen / "nothing.md"), "--slug", SLUG,
                    "--version", "1")
    assert code == 4 and p.calls() == [], out


def test_a_decoy_table_doesnt_hide_a_large_task(make):
    """Sizes come from the table under ## Tasks only, as the store reads it."""
    p = make("automatic")
    big = WORK_PLAN.replace("| reviewer passes | S |", "| reviewer passes | L |")
    decoy = "## Summary\n\n| id | size |\n|---|---|\n| T1 | S |\n| T2 | S |\n\n"
    (p.frozen / "work-plan.md").write_text(big.replace("# Work plan\n", "# Work plan\n\n" + decoy))
    code, out = run(p, *plan_args(p))
    assert code == 3 and any("size L is over" in r for r in out["approval_needed"]), out
    assert p.calls() == []


def test_a_card_plan_with_no_task_table_needs_approval(make):
    p = make("automatic")
    (p.frozen / "work-plan.md").write_text(WORK_PLAN.replace("## Tasks", "## Work"))
    p.hashes = plans.file_hashes(p.frozen)
    code, out = run(p, *plan_args(p))
    assert code == 3 and any("no task table under '## Tasks'" in r for r in out["approval_needed"]), out
    assert p.calls() == []
    p.approve()  # with the owner's approval it reaches the store, whose own parser then judges the table
    code, out = run(p, *plan_args(p))
    assert code == 0 and len(p.calls()) == 1, out


# --------------------------------------------------------------------------
# One reader: the core and the files store see the same table (round 3)

BIG = WORK_PLAN.replace("| reviewer passes | S |", "| reviewer passes | L |")
HEAD = "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
SMALL_ROWS = "| T1 | Draft | build | posts/a.md | | ok | S |\n| T2 | Review | review | | T1 | ok | S |\n"
DOUBLED = "## Tasks\n\n|" + HEAD + SMALL_ROWS + "\n"   # `|| id | ...` above the real table
NBSP = "##\u00a0Tasks\n\n" + HEAD + SMALL_ROWS + "\n"    # a heading with a no-break space


@pytest.fixture
def files_store(ns_root, capsys):
    return lambda: Project(ns_root, capsys, "automatic", store="files")


@pytest.mark.parametrize("decoy", [DOUBLED, NBSP], ids=["doubled-leading-pipe", "no-break-space-heading"])
def test_a_decoy_table_is_refused_with_the_real_files_store(files_store, decoy):
    p = files_store()
    (p.frozen / "work-plan.md").write_text(BIG.replace("## Tasks", decoy.rstrip("\n") + "\n\n## Tasks", 1))
    code, out = p.from_plan()
    assert code == 3, out
    assert any("size L is over" in r for r in out["approval_needed"]), out
    assert not (p.root / "factories" / FACTORY / "tasks").exists()  # no tasks created


@pytest.mark.parametrize("decoy", ["", DOUBLED, NBSP], ids=["plain", "doubled-leading-pipe", "no-break-space-heading"])
def test_the_core_and_the_files_store_read_identical_rows(decoy):
    import importlib.util
    spec = importlib.util.spec_from_file_location("round3_from_plan", ADAPTER_DIR / "from_plan.py")
    fp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fp)
    text = BIG.replace("## Tasks", decoy.rstrip("\n") + "\n\n## Tasks", 1) if decoy else BIG
    assert fp.read_table(text) == plans.read_task_table(text)
    assert [r["size"] for r in plans.read_task_table(text)] == ["S", "L"]
    assert "card_plan_gate" not in (ADAPTER_DIR / "from_plan.py").read_text()
