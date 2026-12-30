"""tasks from-plan on a frozen card plan (card-plans, acceptance check 5, decision D2).

A plan in the factory's own plans folder starts only from its frozen v<N>/ copy. It needs an
owner's approval event matching the frozen files' hashes when the factory isn't automatic, the
plan's envelope goes beyond the factory's, or a for: plan request was filed for it; otherwise
the frozen copy and the lead's logged start decision are its record.
"""

from __future__ import annotations

import json

import pytest

import ns
from nslib import Refused, ids, ledger, plans, records
from taskstore_support import NOW, agent, write_agents

FACTORY = "acme"
SLUG = "launch-post"
ENVELOPE = {"threads_at_once": 2, "threads_per_day": 4, "review_rounds": 2, "deadline": "8h", "largest_plan": "M"}
TYPE = {
    "type": "texttype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["task_store"], "optional": []}, "lifetime": "always-on",
    "plan_home": {"where": "project_files", "path": "factories/{factory}/plans/{slug}/", "approved_by": "card"},
    "registry": "registry.yaml", "tools": {"tasks": {"role": "task_store"}},
    "agents": {"editor": {"kind": "lead", "lifetime": "persistent", "tools": ["tasks"]},
               "writer": {"kind": "worker", "lifetime": "transitory", "max_at_once": 2, "tools": ["tasks"]}},
    "actions": {}, "triggers": [{"kind": "request"}],
}
ROWS = ("| T1 | Draft the post | build | posts/launch.md | | post reads well | S |\n"
        "| T2 | Review the post | review | | T1 | reviewer passes | S |\n")


def work_plan(envelope="| 2 | 3 | 2 | 6h |", rows=ROWS):
    return (f"---\nplan: {SLUG}\nversion: 1\n---\n\n# Work plan\n\n## Tasks\n\n"
            "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n" + rows
            + "\n## Envelope\n\n| threads_at_once | threads_in_total | review_rounds | deadline |\n|---|---|---|---|\n"
            + envelope + "\n")


class Project:
    def __init__(self, root, capsys, mode, envelope_row, rows=ROWS):
        self.root, self.capsys = root, capsys
        (root / "nightshift.yaml").write_text(records.dump_yaml({
            "skill": "nightshift-core 0.1", "time_zone": "UTC", "services": {"task_store": "files"},
            "threads_max": 6, "factories": [FACTORY]}))
        tdir = root / "factories" / FACTORY / "type"
        tdir.mkdir(parents=True)
        (tdir / "type.yaml").write_text(records.dump_yaml({**TYPE, "mode": mode, "envelope": ENVELOPE}))
        (tdir / "registry.yaml").write_text(records.dump_yaml({}))
        (root / "factories" / FACTORY / "factory.yaml").write_text(records.dump_yaml({"factory": FACTORY}))
        write_agents(root, [agent("orchestrator", "orchestrator", None, 1), agent("editor", "lead", FACTORY, 1)])
        self.draft = root / "factories" / FACTORY / "plans" / SLUG
        self.draft.mkdir(parents=True)
        (self.draft / "design.md").write_text(f"---\nplan: {SLUG}\nversion: 1\nfactory: {FACTORY}\n---\n\n# Plan\n")
        (self.draft / "work-plan.md").write_text(work_plan(envelope_row, rows))
        (self.draft / "decisions.md").write_text("# Decisions\n")
        code, out = self.run("plan", "freeze", "--factory", FACTORY, "--slug", SLUG, "--lead-number", "1")
        assert code == 0, out
        self.hashes = out["hashes"]

    def run(self, *argv, role="editor"):
        code = ns.main(["--root", str(self.root), "--role", role, "--now", NOW, *argv])
        return code, json.loads(self.capsys.readouterr().out)

    def from_plan(self, plan=None):
        plan = plan or self.draft / "v1" / "work-plan.md"
        return self.run("tasks", "from-plan", "--factory", FACTORY, "--plan", str(plan), "--slug", SLUG,
                        "--version", "1", "--lead-number", "1")

    def request(self, **extra):
        rid = ids.new_id("editor")
        fields = {"id": rid, "kind": "approval", "for": "plan", "factory": FACTORY, "plan": f"{SLUG}/v1",
                  "hashes": self.hashes, **extra}
        (self.root / "requests").mkdir(exist_ok=True)
        (self.root / "requests" / f"{rid}.md").write_text(records.join_front_matter(fields, ""))
        return rid

    def approve(self, hashes=None, rid="editor-20261230T100000Z-abcd", **extra):
        ctx = records.make_ctx(self.root, role="orchestrator", now=records.parse_time(NOW))
        hashes = hashes or self.hashes
        fields = {"request": rid, "for": "plan", "approved_by": "owner", "hashes": hashes, **extra}
        eid, _ = ledger.append(ctx, "approval", factory=FACTORY, source="card:cmsg_01Example",
                               hash=hashes[-1]["hash"], fields=fields)
        return eid


@pytest.fixture
def make(ns_root, capsys):
    return lambda mode="hands-on", envelope="| 2 | 3 | 2 | 6h |", rows=ROWS: Project(ns_root, capsys, mode, envelope, rows)


# The four cases in design.md

def test_hands_on_without_approval_is_refused(make):
    p = make("hands-on")
    code, out = p.from_plan()
    assert code == 3 and "needs the owner's approval" in out["error"]["message"]
    assert any("mode is hands-on" in r for r in out["approval_needed"])
    assert not (p.root / "factories" / FACTORY / "tasks").exists()


def test_hands_on_with_a_matching_approval_creates_the_tasks(make):
    p = make("hands-on")
    eid = p.approve()
    code, out = p.from_plan()
    assert code == 0, out
    assert out["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"] and out["approval"] == eid


def test_automatic_inside_the_envelope_needs_no_approval(make):
    p = make("automatic")
    code, out = p.from_plan()
    assert code == 0, out
    assert out["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"]
    assert out["approval_needed"] == [] and out["approval"] is None


@pytest.mark.parametrize("row, why", [
    ("| 3 | 3 | 2 | 6h |", "threads_at_once 3 is over"),
    ("| 2 | 5 | 2 | 6h |", "threads_in_total 5 is over the factory's threads_per_day"),
    ("| 2 | 3 | 2 | 2d |", "deadline 2d is over"),
    ("| | 3 | 2 | 6h |", "isn't a whole number"),
])
def test_automatic_beyond_the_envelope_without_approval_is_refused(make, row, why):
    p = make("automatic", row)
    code, out = p.from_plan()
    assert code == 3 and any(why in r for r in out["approval_needed"]), out


# Around them

def test_automatic_beyond_the_envelope_with_approval_creates(make):
    p = make("automatic", "| 3 | 3 | 2 | 6h |")
    p.approve()
    assert p.from_plan()[0] == 0


def test_automatic_with_a_request_for_the_plan_needs_its_approval(make):
    p = make("automatic")
    rid = p.request()
    code, out = p.from_plan()
    assert code == 3 and any(rid in r for r in out["approval_needed"])
    p.approve(rid=rid)
    assert p.from_plan()[0] == 0


def test_a_request_for_another_plan_version_doesnt_count(make):
    p = make("automatic")
    p.request(plan=f"{SLUG}/v2")
    assert p.from_plan()[0] == 0


def test_an_approval_for_other_hashes_is_refused(make):
    p = make("hands-on")
    p.approve(hashes=[{"effect": "design", "hash": "a" * 64}, {"effect": "work-plan", "hash": "b" * 64}])
    assert p.from_plan()[0] == 3


def test_a_frozen_file_changed_after_approval_is_refused(make):
    p = make("hands-on")
    p.approve()
    f = p.draft / "v1" / "design.md"
    f.write_text(f.read_text() + "\nA late edit.\n")
    code, out = p.from_plan()
    assert code == 3 and out["hashes"] != p.hashes


def test_an_approval_not_for_a_plan_doesnt_count(make):
    p = make("hands-on")
    p.approve(**{"for": "effect"})
    assert p.from_plan()[0] == 3


def test_the_draft_never_makes_tasks(make):
    p = make("automatic")
    code, out = p.from_plan(plan=p.draft / "work-plan.md")
    assert code == 3 and "frozen copy" in out["error"]["message"]


def test_a_plan_outside_the_plans_folder_is_not_gated(make, tmp_path):
    """A plan approved by merge (in a repo, not in project files) is unchanged by this."""
    p = make("hands-on")
    other = tmp_path / "repo" / "docs" / "plans" / SLUG
    other.mkdir(parents=True)
    (other / "work-plan.md").write_text(work_plan())
    code, out = p.from_plan(plan=other / "work-plan.md")
    assert code == 0 and "approval_needed" not in out


def test_a_task_larger_than_largest_plan_needs_approval(make):
    rows = ROWS.replace("| posts/launch.md | | post reads well | S |", "| posts/launch.md | | post reads well | L |")
    p = make("automatic", rows=rows)
    code, out = p.from_plan()
    assert code == 3 and any("size L is over the factory's largest_plan M" in r for r in out["approval_needed"])
    p.approve()
    assert p.from_plan()[0] == 0


def test_a_task_at_largest_plan_needs_none(make):
    p = make("automatic", rows=ROWS.replace("| post reads well | S |", "| post reads well | M |"))
    assert p.from_plan()[0] == 0


# The gate is the core's (nslib.plans), not the adapter's

def test_the_gate_runs_without_any_task_store(make):
    """Called on its own, with only the project files: no adapter, no store."""
    p = make("hands-on")
    (p.root / "nightshift.yaml").write_text(records.dump_yaml({"factories": [FACTORY]}))  # no task store chosen
    frozen = p.draft / "v1" / "work-plan.md"
    rows = [{"id": "T1", "size": "S"}]
    with pytest.raises(Refused):
        plans.card_plan_gate(p.root, FACTORY, frozen, SLUG, 1, rows)
    eid = p.approve()
    assert plans.card_plan_gate(p.root, FACTORY, frozen, SLUG, 1, rows)["approval"] == eid
    assert plans.card_plan_gate(None, FACTORY, frozen, SLUG, 1, rows)["approval"] == eid  # root found from the path


def test_from_plan_with_a_store_that_has_no_root_still_runs_the_gate(make):
    """Another task store's object need not carry a root: the gate finds it from the plan's path."""
    from taskstore_support import ADAPTER_DIR
    import importlib.util
    spec = importlib.util.spec_from_file_location("t2_from_plan", ADAPTER_DIR / "from_plan.py")
    fp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fp)

    class BareStore:  # only the operations from-plan is built on, and no root
        def list(self, factory):
            return []

        def create(self, *a, **k):
            raise AssertionError("nothing may be created before the gate passes")

    p = make("hands-on")
    with pytest.raises(Refused, match="needs the owner's approval"):
        fp.from_plan(BareStore(), FACTORY, str(p.draft / "v1" / "work-plan.md"), SLUG, 1, 1)
