"""rule check and rule suspend (plan approval-rules v1, T2): acceptance checks 1 (change class), 2 and the
suspend half of 4.

Each test builds a small project: nightshift.yaml with the task files adapter, a factory of a made-up
content type, agents.json with a lead and reviewers on different models, a frozen plan
``launch-post/v1`` with its request and the lead's run record, a passing ``review`` event from two
reviewers, and a rule AR-1 that names every condition kind, put in force by an applied change and its
``rule`` ledger event. A test changes one thing and runs ns.py as the orchestrator would. Round 1's
review cases (every way a plan got through) each have a test below.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
for p in (SCRIPTS, CORE / "tests" / "validate"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ns  # noqa: E402
from nslib import effective, hashing, ledger, records, rules  # noqa: E402

NOW = "2026-12-30T10:00:00Z"
FACTORY = "acme"
SLUG = "launch-post"
PLAN = f"{SLUG}/v1"
REQUEST = "acme-lead-20261230T090000Z-r1q1"
RUN = "acme-lead-20261230T080000Z-u1n1"
CHANGE = "orchestrator-20261230T070000Z-ch01"
INTAKE = "orchestrator-20261230T075000Z-i1n1"

HEAD = "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
ROWS = ["| T1 | Draft the post | build | posts/launch.md | | post reads well | S |",
        "| T2 | Review the post | review | | T1 | reviewer passes | S |"]
ENVELOPE = ("## Envelope\n\n| threads_at_once | threads_in_total | review_rounds | deadline |\n|---|---|---|---|\n"
            "| 1 | 2 | 2 | 2d |\n")

TYPE = {
    "type": "contenttype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": ["task_store"], "optional": []}, "mode": "hands-on", "lifetime": "always-on",
    "registry": "registry.yaml", "tools": {"tasks": {"role": "task_store"}},
    "agents": {"acme-lead": {"kind": "lead", "lifetime": "persistent", "tools": ["tasks"]},
               "reviewer": {"kind": "reviewer", "lifetime": "transitory", "max_at_once": 3, "tools": []}},
    "actions": {}, "triggers": [{"kind": "request"}],
}

RULE = {"skill": "0.1.0", "written_at": NOW, "role": "orchestrator", "id": "AR-1", "short": "Small launch posts",
        "covers": "Small plans for one launch post", "factories": [FACTORY],
        "when": [{"kind": "max_size", "value": "S"}, {"kind": "touches_only", "value": ["posts/**"]},
                 {"kind": "no_new_effect_types", "value": True}, {"kind": "inside_envelope", "value": True},
                 {"kind": "trusted_input", "value": True}],
        "reviewer": "fresh_different_model", "sample": 5, "expires": "2027-03-31", "status": "active"}

ALL_NAMES = ["max_size", "touches_only", "no_new_effect_types", "inside_envelope", "trusted_input", "reviewer",
             "plan_only", "no_product_decision", "no_policy_change"]


def agent(role, kind, factory=None, model="opus", state="running"):
    return {"role": role, "kind": kind, "factory": factory, "thread": "cmsg_01Example", "model": model,
            "standing": kind in ("lead", "orchestrator"), "state": state, "last_seen": NOW, "lead_number": 1}


def design(effects="No outside effect.", extra=""):
    return (f"---\nplan: {SLUG}\nversion: 1\nfactory: {FACTORY}\nlead: acme-lead\n---\n\n# Launch post\n\n"
            f"## Goal and why\n\nTell people.\n\n{extra}## Effects\n\n{effects}\n\n## Open decisions\n\nNone.\n")


def work_plan(rows=ROWS, envelope=ENVELOPE):
    return (f"---\nplan: {SLUG}\nversion: 1\n---\n\n# Work plan\n\n## Tasks\n\n" + HEAD + "\n".join(rows)
            + "\n\n" + envelope)


DECISIONS = ("# Decisions\n\n## D1: post length\n\n- size: minor\n- status: settled\n- decided_by: acme-lead\n")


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
        (root / "factories" / FACTORY / "factory.yaml").write_text(records.dump_yaml({"factory": FACTORY, "envelope": {
            "threads_at_once": 2, "threads_per_day": 4, "review_rounds": 2, "deadline": "3d", "largest_plan": "M"}}))
        (root / "status").mkdir()
        self.team()
        self.plan()
        self.intake("trusted")
        self.run_record([])
        self.request()
        self.rule()
        self.put_in_force()
        self.reviewed()

    def reviewed(self):
        """Both reviewers pass the frozen plan as it stands; reviewer-2 has ended since (its review still counts)."""
        self.review("reviewer-1", "pass")
        self.review("reviewer-2", "pass")

    def team(self, reviewer_2="running", model_2=None):
        self.model_2 = model_2 = model_2 or getattr(self, "model_2", "fable")
        self.agents([agent("orchestrator", "orchestrator"), agent("acme-lead", "lead", FACTORY, "opus"),
                     agent("reviewer-1", "reviewer", FACTORY, "sonnet"),
                     agent("reviewer-2", "reviewer", FACTORY, model_2, state=reviewer_2),
                     agent("reviewer-9", "reviewer", "example-site", "fable"),
                     agent("coder-1", "worker", FACTORY, "haiku")])

    def frozen_hash(self):
        """What a reviewer cites: the hash of the whole frozen folder (ns.py hash --tree)."""
        return hashing.digest_tree(self.root / "factories" / FACTORY / "plans" / SLUG / "v1")

    def review(self, role, result, plan=PLAN, factory=FACTORY, h=None):
        """The reviewer writes its own verdict while it runs; reviewer-2 ends afterwards."""
        self.team()
        code, out = self.run("ledger", "append", "review", "--factory", factory, "--hash", h or self.frozen_hash(),
                             "--set", f"plan={plan}", "--set", f"result={result}", role=role)
        self.team(reviewer_2="archived")
        return code, out

    def put_in_force(self, action="added", change=None):
        """An applied change that carries rules/AR-1.md, and its rule ledger event over the file as written.
        Each call is a new change (CHANGE first), unless ``change`` names one."""
        from nslib.effective import files_to_body
        self.changes = getattr(self, "changes", 0) + 1
        change = change or (CHANGE if self.changes == 1 else f"orchestrator-20261230T07{self.changes:02d}00Z-ch01")
        text = (self.root / "rules" / "AR-1.md").read_text()
        d = self.root / "changes"
        d.mkdir(exist_ok=True)
        (d / f"{change}.md").write_text(records.join_front_matter(
            {"skill": "0.1.0", "written_at": NOW, "id": change, "short": "Add AR-1", "factory": None,
             "command": "/factory rules add", "class": "loosen", "status": "active"},
            "A rule.\n\n" + files_to_body({"rules/AR-1.md": text})))
        ctx = records.make_ctx(self.root, role="orchestrator", now=records.parse_time(NOW))
        ledger.append(ctx, "rule", factory=None, source={"kind": "ledger", "id": "orchestrator-20261230T065900Z-ap01"},
                      hash=hashing.digest(text), fields={"rule": "AR-1", "action": action, "change": change})

    def agents(self, rows):
        (self.root / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW,
                                                                      "agents": rows}))

    def plan(self, design_text=None, work_text=None, decisions=DECISIONS, reviewed=True):
        v1 = self.root / "factories" / FACTORY / "plans" / SLUG / "v1"
        v1.mkdir(parents=True, exist_ok=True)
        (v1 / "design.md").write_text(design_text if design_text is not None else design())
        (v1 / "work-plan.md").write_text(work_text if work_text is not None else work_plan())
        (v1 / "decisions.md").write_text(decisions)
        if reviewed and (self.root / "ledger").is_dir():
            self.request()  # the lead asks again at the new hashes
            self.reviewed()  # and the reviewers pass the plan as frozen now

    def intake(self, trust):
        d = self.root / "factories" / FACTORY / "intake"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{INTAKE}.md").write_text(records.join_front_matter(
            {"skill": "0.1.0", "written_at": NOW, "id": INTAKE, "role": "orchestrator", "kind": "request",
             "trust": trust}, "A made-up ask.\n"))

    def run_record(self, notes, run=RUN, intake=INTAKE):
        d = self.root / "factories" / FACTORY / "runs" / "2026-12"
        d.mkdir(parents=True, exist_ok=True)
        trigger = {"kind": "request", "at": NOW, **({"intake": intake} if intake else {})}
        (d / f"{run}.md").write_text(records.join_front_matter(
            {"skill": "0.1.0", "written_at": NOW, "id": run, "factory": FACTORY, "lead_number": 1,
             "trigger": trigger, "plan": PLAN, "timeline": [{"at": NOW, "note": n} for n in notes]}))

    def request(self, **extra):
        from nslib import plans
        d = self.root / "requests"
        d.mkdir(exist_ok=True)
        v1 = self.root / "factories" / FACTORY / "plans" / SLUG / "v1"
        hashes = plans.file_hashes(v1) if all((v1 / n).is_file() for n in plans.HASHED) else []
        fields = {"skill": "0.1.0", "written_at": NOW, "id": REQUEST, "role": "acme-lead", "kind": "approval",
                  "for": "plan", "factory": FACTORY, "plan": PLAN, "hashes": hashes, **extra}
        (d / f"{REQUEST}.md").write_text(records.join_front_matter(fields, "## Details\n"))

    def rule(self, in_force=False, **changes):
        d = self.root / "rules"
        d.mkdir(exist_ok=True)
        (d / "AR-1.md").write_text(records.join_front_matter({**RULE, **changes}))
        if in_force:  # changed through an applied change the owner approved
            self.put_in_force("changed")

    def run(self, *argv, role="orchestrator", now=NOW):
        code = ns.main(["--root", str(self.root), "--role", role, "--now", now, *argv])
        return code, json.loads(self.capsys.readouterr().out)

    def check(self, **kw):
        return self.run("rule", "check", "--rule", "AR-1", "--request", REQUEST, **kw)


@pytest.fixture
def project(ns_root, capsys):
    return Project(ns_root, capsys)


def results(out):
    return {c["name"]: c["result"] for c in out["conditions"]}


def failed_only(project, name):
    code, out = project.check()
    assert code == 1, out
    res = results(out)
    assert [n for n, r in res.items() if r == "fail"] == [name], out["conditions"]
    assert name in out["error"]["message"] and out["passed"] is False
    return {c["name"]: c for c in out["conditions"]}[name]["evidence"]


# --------------------------------------------------------------------------
# A plan that meets everything passes, with every condition and exclusion listed once

def test_a_plan_meeting_every_condition_passes(project):
    code, out = project.check()
    assert code == 0, out
    assert out["passed"] is True and out["rule"] == "AR-1" and out["request"] == REQUEST
    assert [c["name"] for c in out["conditions"]] == ALL_NAMES
    assert all(c["result"] == "pass" and c["evidence"] for c in out["conditions"])


def test_exclusions_are_checked_when_when_omits_them(project):
    project.rule(in_force=True, when=[{"kind": "max_size", "value": "M"}])
    code, out = project.check()
    assert code == 0, out
    assert [c["name"] for c in out["conditions"]] == [
        "max_size", "reviewer", "plan_only", "no_product_decision", "no_policy_change", "trusted_input",
        "inside_envelope"]


# --------------------------------------------------------------------------
# Each condition kind fails in turn, named

def test_max_size_fails(project):
    project.plan(work_text=work_plan([ROWS[0], ROWS[1].replace("| S |", "| M |")]))
    assert "T2 is M" in failed_only(project, "max_size")


def test_touches_only_fails(project):
    project.plan(work_text=work_plan([ROWS[0].replace("posts/launch.md", "pages/home.md"), ROWS[1]]))
    assert "pages/home.md" in failed_only(project, "touches_only")


def test_no_new_effect_types_fails(project):
    known = sorted(effective.effective(project.root, FACTORY)[0].get("effects") or {})
    effects = "The task changes `launch_rocket_now` once." + (f" It uses `{known[0]}`." if known else "")
    project.plan(design_text=design(effects=effects))
    assert "launch_rocket_now" in failed_only(project, "no_new_effect_types")


def test_inside_envelope_fails_without_an_envelope_table(project):
    project.plan(work_text=work_plan(envelope=""))
    assert "no envelope table" in failed_only(project, "inside_envelope")


def test_trusted_input_fails_on_an_untrusted_intake(project):
    project.intake("untrusted")
    assert "untrusted" in failed_only(project, "trusted_input")


# --------------------------------------------------------------------------
# The reviewer condition (D1, its source settled as D2: review events the reviewers write)

def test_reviewer_fails_without_a_fresh_reviewer(project):
    project.review("reviewer-2", "fail")
    assert "no fresh reviewer" in failed_only(project, "reviewer")


def test_a_later_fail_from_the_same_reviewer_blocks(project):
    project.review("reviewer-1", "fail")
    project.review("reviewer-2", "fail")
    ev = failed_only(project, "reviewer")
    assert "no passing review" in ev and "fail" in ev


@pytest.mark.parametrize("same_as", ["opus", "sonnet"])  # the lead's model, then the plan reviewer's
def test_reviewer_fails_when_the_fresh_reviewer_shares_a_model(project, same_as):
    project.team(model_2=same_as, reviewer_2="archived")
    assert "no fresh reviewer on another model" in failed_only(project, "reviewer")


def test_a_reviewer_of_another_factory_doesnt_count(project):
    """Round 1, fix 2: the named reviewers moved to another factory and ended."""
    rows = [agent("orchestrator", "orchestrator"), agent("acme-lead", "lead", FACTORY, "opus"),
            agent("reviewer-1", "reviewer", "example-site", "sonnet", state="archived"),
            agent("reviewer-2", "reviewer", "example-site", "fable", state="archived")]
    project.agents(rows)
    assert "isn't a reviewer of factory acme" in failed_only(project, "reviewer")


@pytest.mark.parametrize("which", ["plan", "factory", "hash"])
def test_a_review_of_another_plan_factory_or_hash_doesnt_count(project, which):
    for p in (project.root / "ledger").rglob("*.md"):
        if "kind: review" in p.read_text():
            p.unlink()
    project.review("reviewer-1", "pass")
    other = project.root / "factories" / FACTORY / "plans" / "other-post" / "v1"
    other.mkdir(parents=True)
    if which == "plan":
        project.review("reviewer-2", "pass", plan="other-post/v1")
    elif which == "factory":
        import shutil
        site = project.root / "factories" / "example-site"
        shutil.copytree(project.root / "factories" / FACTORY / "type", site / "type")
        (site / "factory.yaml").write_text(records.dump_yaml({"factory": "example-site"}))
        shutil.copytree(project.root / "factories" / FACTORY / "plans" / SLUG / "v1", site / "plans" / SLUG / "v1")
        code, out = project.review("reviewer-9", "pass", factory="example-site")
        assert code == 0, out
    else:
        project.review("reviewer-2", "pass", h="ab" * 32)
    assert "no fresh reviewer" in failed_only(project, "reviewer")


def test_only_a_reviewer_of_the_factory_writes_a_review(project):
    for role in ("coder-1", "acme-lead", "reviewer-9", "orchestrator"):
        code, out = project.review(role, "pass")
        assert code == 3, (role, out)
    code, out = project.review("reviewer-1", "pass", plan="no-such/v1")
    assert code == 4, out
    code, out = project.run("ledger", "append", "review", "--factory", FACTORY, "--hash", project.frozen_hash(),
                            "--source", "message:cmsg_01X", "--set", f"plan={PLAN}", "--set", "result=pass",
                            role="reviewer-1")
    assert code == 3, out
    code, out = project.review("reviewer-1", "maybe")
    assert code == 2, out


def test_reviewer_fails_when_a_reviewer_left_agents_json(project):
    project.agents([agent("orchestrator", "orchestrator"), agent("acme-lead", "lead", FACTORY, "opus"),
                    agent("reviewer-1", "reviewer", FACTORY, "sonnet")])
    assert "reviewer-2 isn't in status/agents.json" in failed_only(project, "reviewer")


# --------------------------------------------------------------------------
# Each fixed exclusion fails even when the rule's when omits it

@pytest.fixture
def minimal(project):
    project.rule(in_force=True, when=[{"kind": "max_size", "value": "M"}])
    return project


@pytest.mark.parametrize("field,value,found", [("size", "major", "is major"), ("status", "open", "is open"),
                                               ("decided_by", "owner", "not a role of the factory")])
def test_no_product_decision_fails(minimal, field, value, found):
    minimal.plan(decisions=DECISIONS.replace({"size": "- size: minor", "status": "- status: settled",
                                              "decided_by": "- decided_by: acme-lead"}[field], f"- {field}: {value}"))
    assert found in failed_only(minimal, "no_product_decision")


def test_an_open_decision_in_design_md_fails(minimal):
    minimal.plan(design_text=design().replace("## Open decisions\n\nNone.", "## Open decisions\n\n- Which channel?"))
    assert "open decisions" in failed_only(minimal, "no_product_decision")


@pytest.mark.parametrize("touch", ["nightshift.yaml", "principles.md", "rules/AR-2.md",
                                   f"factories/{FACTORY}/factory.yaml", "context/house-rules.md"])
def test_no_policy_change_fails_on_a_policy_touch(minimal, touch):
    ctx = minimal.root / "context"
    ctx.mkdir(exist_ok=True)
    (ctx / "house-rules.md").write_text("---\nkind: policy\n---\n\nRules agents follow.\n")
    minimal.plan(work_text=work_plan([ROWS[0].replace("posts/launch.md", touch), ROWS[1]]))
    assert touch in failed_only(minimal, "no_policy_change")


def test_no_policy_change_fails_on_a_heading_that_changes_limits(minimal):
    minimal.plan(design_text=design(extra="## Raise the review limits\n\nMore rounds.\n\n"))
    assert "Raise the review limits" in failed_only(minimal, "no_policy_change")


def test_the_when_exclusions_still_run_when_omitted(minimal):
    minimal.intake("untrusted")
    minimal.plan(work_text=work_plan(envelope=""))
    code, out = minimal.check()
    assert code == 1
    res = results(out)
    assert res["trusted_input"] == "fail" and res["inside_envelope"] == "fail"


# --------------------------------------------------------------------------
# Refusals (exit 3) and missing things (exit 4)

@pytest.mark.parametrize("changes", [{"status": "suspended"}, {"status": "revoked"}, {"expires": "2026-12-29"},
                                     {"factories": ["example-site"]}])
def test_rule_not_in_force_or_not_covering_is_refused(project, changes):
    project.rule(in_force=True, **changes)
    code, out = project.check()
    assert code == 3, out


def test_the_last_day_still_counts(project):
    project.rule(in_force=True, expires="2026-12-30", factories="all")
    assert project.check()[0] == 0


def test_a_request_not_for_a_plan_is_refused(project):
    project.request(**{"for": "merge"})
    assert project.check()[0] == 3


def test_only_the_orchestrator_checks(project):
    for role in ("acme-lead", "reviewer-1", "steward"):
        assert project.check(role=role)[0] == 3


def test_missing_rule_request_or_plan(project):
    assert project.run("rule", "check", "--rule", "AR-9", "--request", REQUEST)[0] == 4
    assert project.run("rule", "check", "--rule", "AR-1", "--request", "acme-lead-20261230T090000Z-zzzz")[0] == 4
    project.request(plan=f"{SLUG}/v2")
    assert project.check()[0] == 4
    assert project.run("rule", "check", "--rule", "R-1", "--request", REQUEST)[0] == 2


# --------------------------------------------------------------------------
# rule suspend (the suspend half of check 4)

def test_suspend_writes_the_event_and_later_checks_refuse(project):
    code, out = project.run("rule", "suspend", "--rule", "AR-1", "--reason", "a plan under it failed check 2",
                            "--source", "ledger:reviewer-1-20261230T095500Z-c1x7")
    assert code == 0, out
    assert out["rule"] == "AR-1" and out["status"] == "suspended"
    fields, _ = records.read(project.root / "rules" / "AR-1.md")
    assert fields["status"] == "suspended" and fields["covers"] == RULE["covers"]
    added, ev = ledger.events(project.root, kind="rule")
    assert added["action"] == "added"
    assert ev["id"] == out["event"] and ev["role"] == "orchestrator" and ev["factory"] is None
    assert ev["rule"] == "AR-1" and ev["action"] == "suspended" and ev["reason"] == "a plan under it failed check 2"
    assert ev["source"] == {"kind": "ledger", "id": "reviewer-1-20261230T095500Z-c1x7"}
    assert ev["hash"] == hashing.digest_file(project.root / "rules" / "AR-1.md")
    assert project.check()[0] == 3
    again = project.run("rule", "suspend", "--rule", "AR-1", "--reason", "again", "--source", "message:cmsg_01X")
    assert again[0] == 3  # only an active rule is suspended
    assert len(ledger.events(project.root, kind="rule")) == 2


def test_suspend_is_the_orchestrators_and_needs_a_rule(project):
    args = ("rule", "suspend", "--rule", "AR-1", "--reason", "r", "--source", "message:cmsg_01X")
    assert project.run(*args, role="acme-lead")[0] == 3
    assert records.read(project.root / "rules" / "AR-1.md")[0]["status"] == "active"
    assert project.run("rule", "suspend", "--rule", "AR-7", "--reason", "r", "--source", "message:cmsg_01X")[0] == 4
    bad = project.run("rule", "suspend", "--rule", "AR-1", "--reason", "r", "--source", "nonsense")
    assert bad[0] == 2 and records.read(project.root / "rules" / "AR-1.md")[0]["status"] == "active"


# --------------------------------------------------------------------------
# Check 1: any change under rules/ is the owner's

def test_a_change_under_rules_is_the_owners(ns_root):
    from nslib.classify import classify
    from t6_project import good_spec, write_change, write_project
    root = write_project(ns_root, good_spec())
    cid = "orchestrator-20261230T100000Z-ru11"
    write_change(root, cid, {"rules/AR-1.md": records.join_front_matter(RULE)}, factory=None,
                 command="/factory rules add")
    out = classify(root, cid)
    assert out["class"] == "loosen" and "rules/" in out["class_rule"]
    # Even a change that only lowers a rule's sample is the owner's: it is a rule.
    (root / "rules").mkdir(exist_ok=True)
    (root / "rules" / "AR-1.md").write_text(records.join_front_matter(RULE))
    write_change(root, cid, {"rules/AR-1.md": records.join_front_matter({**RULE, "sample": 2})}, factory=None,
                 command="/factory rules change")
    assert classify(root, cid)["class"] == "loosen"


def test_no_vendor_or_factory_name_in_the_module():
    text = (SCRIPTS / "nslib" / "rules.py").read_text().lower()
    for word in ("github", "vercel", "beads", "openai", "slack", "notion", "development", "content factory"):
        assert word not in text, word


# --------------------------------------------------------------------------
# Round 1 review cases: each got a plan through before, each must not now

def test_a1_a_rule_file_with_no_rule_event_is_refused(project):
    for p in (project.root / "ledger").rglob("*.md"):
        if "kind: rule" in p.read_text():
            p.unlink()
    code, out = project.check()
    assert code == 3 and "no rule event" in out["error"]["message"], out
    code, out = project.run("rule", "suspend", "--rule", "AR-1", "--reason", "r", "--source", "message:cmsg_01X")
    assert code == 3, out


def test_a2_a_suspended_rule_set_back_to_active_by_hand_is_refused(project):
    assert project.run("rule", "suspend", "--rule", "AR-1", "--reason", "r", "--source", "message:cmsg_01X")[0] == 0
    path = project.root / "rules" / "AR-1.md"
    path.write_text(path.read_text().replace("status: suspended", "status: active"))
    code, out = project.check()
    assert code == 3 and "suspended" in out["error"]["message"], out


def test_a3_an_expired_rule_edited_by_hand_is_refused(project):
    project.rule(in_force=True, expires="2026-12-01")
    assert project.check()[0] == 3
    path = project.root / "rules" / "AR-1.md"
    fields, body = records.read(path)
    path.write_text(records.join_front_matter({**fields, "expires": "2099-12-31", "when": []}, body))
    code, out = project.check()
    assert code == 3 and "edited outside a change" in out["error"]["message"], out


def test_a_rule_event_needs_an_applied_change_carrying_the_rule(project):
    change = project.root / "changes" / f"{CHANGE}.md"
    change.write_text(change.read_text().replace("status: active", "status: proposed"))
    code, out = project.check()
    assert code == 3 and "isn't an applied change" in out["error"]["message"], out
    change.unlink()
    assert project.check()[0] == 3


def _runs(project):
    return list((project.root / "factories" / FACTORY / "runs").rglob("*.md"))


def test_trusted_input_fails_when_the_run_record_leaves_the_intake_out(project):
    project.intake("untrusted")
    for p in _runs(project):
        p.unlink()
    project.run_record([], intake=None)  # a request trigger with no intake named
    ev = failed_only(project, "trusted_input")
    assert "names no intake item" in ev


def test_trusted_input_reads_the_leads_taken_items(project):
    other = "orchestrator-20261230T076000Z-i2n2"
    d = project.root / "factories" / FACTORY / "intake"
    (d / f"{other}.md").write_text(records.join_front_matter(
        {"skill": "0.1.0", "written_at": NOW, "id": other, "role": "orchestrator", "kind": "request",
         "trust": "untrusted"}, "Outside text.\n"))
    (project.root / "factories" / FACTORY / "status.json").write_text(json.dumps(
        {"skill": "0.1.0", "written_at": NOW, "taken": [{"intake": other, "decision": "taken", "at": NOW}]}))
    assert other in failed_only(project, "trusted_input")


def test_trusted_input_reads_intake_items_that_name_the_plan(project):
    other = "orchestrator-20261230T076000Z-i3n3"
    (project.root / "factories" / FACTORY / "intake" / f"{other}.md").write_text(records.join_front_matter(
        {"skill": "0.1.0", "written_at": NOW, "id": other, "role": "orchestrator", "kind": "request",
         "trust": "untrusted", "fields": {"plan": PLAN}}, "Outside text.\n"))
    assert other in failed_only(project, "trusted_input")


def test_trusted_input_passes_a_scheduled_run_with_no_intake(project):
    for p in _runs(project):
        p.unlink()
    d = project.root / "factories" / FACTORY / "runs" / "2026-12"
    (d / f"{RUN}.md").write_text(records.join_front_matter(
        {"skill": "0.1.0", "written_at": NOW, "id": RUN, "factory": FACTORY, "lead_number": 1,
         "trigger": {"kind": "schedule", "at": NOW}, "plan": PLAN, "timeline": []}))
    code, out = project.check()
    assert code == 0, out


@pytest.mark.parametrize("touch", ["*.yaml", f"factories/{FACTORY}/*.yaml", "r*/AR-1.md", "nightshift/**", "*",
                                   "princip*.md", "**/house-rules.md"])
def test_no_policy_change_fails_on_a_glob_that_can_match_a_policy_file(minimal, touch):
    ctx = minimal.root / "context"
    ctx.mkdir(exist_ok=True)
    (ctx / "house-rules.md").write_text("---\nkind: policy\n---\n\nRules agents follow.\n")
    minimal.plan(work_text=work_plan([ROWS[0].replace("posts/launch.md", touch), ROWS[1]]))
    assert touch in failed_only(minimal, "no_policy_change")


@pytest.mark.parametrize("decision", [
    DECISIONS.replace("decided_by: acme-lead", "decided_by: the owner"),
    DECISIONS.replace("- size: minor\n", ""),
    DECISIONS.replace("- size: minor", "- Size: Major"),
    DECISIONS.replace("- size: minor", "* size: major"),
    DECISIONS.replace("- size: minor", "- size:  major (product)"),
    DECISIONS.replace("- status: settled", "- status: Open"),
])
def test_no_product_decision_reads_decisions_closely(minimal, decision):
    minimal.plan(decisions=decision)
    failed_only(minimal, "no_product_decision")


@pytest.mark.parametrize("missing", ["decisions.md", "design.md"])
def test_a_missing_frozen_file_fails_closed(minimal, missing):
    (minimal.root / "factories" / FACTORY / "plans" / SLUG / "v1" / missing).unlink()
    code, out = minimal.check()
    assert code == 1, out
    res = results(out)
    assert res["no_product_decision"] == "fail"
    if missing == "design.md":
        assert res["no_policy_change"] == "fail" and res["reviewer"] == "fail"


# --------------------------------------------------------------------------
# Round 2 review cases, and the same kind of hole found again

def test_r2_1_no_role_writes_a_rule_event_with_ledger_append(project):
    text = (project.root / "rules" / "AR-1.md").read_text()
    for role in ("acme-lead", "reviewer-1", "coder-1", "orchestrator"):
        code, out = project.run("ledger", "append", "rule", "--hash", hashing.digest(text), "--source",
                                "message:cmsg_01X", "--set", "rule=AR-1", "--set", "action=added",
                                "--set", f"change={CHANGE}", role=role)
        assert code == 3 and "change apply" in out["error"]["message"], (role, out)


def test_r2_1_an_old_change_cited_again_doesnt_lift_a_suspension(project):
    path = project.root / "rules" / "AR-1.md"
    approved = path.read_text()
    assert project.run("rule", "suspend", "--rule", "AR-1", "--reason", "r", "--source", "message:cmsg_01X")[0] == 0
    path.write_text(approved)
    ctx = records.make_ctx(project.root, role="orchestrator", now=records.parse_time(NOW))
    ledger.append(ctx, "rule", factory=None, source={"kind": "ledger", "id": "orchestrator-20261230T065900Z-ap01"},
                  hash=hashing.digest(approved), fields={"rule": "AR-1", "action": "added", "change": CHANGE})
    code, out = project.check()
    assert code == 3 and "already cited" in out["error"]["message"], out


def test_r2_2_a_review_of_one_file_doesnt_count(project):
    v1 = project.root / "factories" / FACTORY / "plans" / SLUG / "v1"
    for p in (project.root / "ledger").rglob("*.md"):
        if "kind: review" in p.read_text():
            p.unlink()
    for role in ("reviewer-1", "reviewer-2"):
        project.review(role, "pass", h=hashing.digest_file(v1 / "work-plan.md"))
    assert "no passing review" in failed_only(project, "reviewer")


def test_r2_2_a_plan_changed_after_its_reviews_fails(project):
    v1 = project.root / "factories" / FACTORY / "plans" / SLUG / "v1"
    (v1 / "decisions.md").write_text(DECISIONS + "\nEdited after the reviews.\n")
    code, out = project.check()
    assert code == 1 and results(out)["reviewer"] == "fail", out
    (v1 / "design.md").write_text(design() + "\nEdited after the request.\n")
    code, out = project.check()
    assert results(out)["plan_only"] == "fail" and "don't match" in out["conditions"][6]["evidence"]


@pytest.mark.parametrize("lead", ["reviewer-1", "coder-1", "someone-else"])
def test_r2_3_the_lead_is_the_requests_writer_and_design_must_agree(project, lead):
    project.plan(design_text=design().replace("lead: acme-lead", f"lead: {lead}"))
    assert "design.md names lead" in failed_only(project, "reviewer")


def test_r2_3_a_request_written_by_a_non_lead_fails(project):
    project.request(role="coder-1")
    assert "isn't a lead of factory" in failed_only(project, "reviewer")


@pytest.mark.parametrize("decisions,why", [
    ("# Decisions\n\n## Decision 1: price\n\n- size: major\n- status: open\n- decided_by: owner\n", "isn't a decision"),
    ("# Decisions\n\n#### D1: price\n\n- size: major\n- status: settled\n- decided_by: acme-lead\n", "not minor"),
    (DECISIONS.replace("- size: minor\n", "- size: minor\n- size: major\n"), "twice"),
    ("# Decisions\n\n**D1: price is major, open, decided by the owner**\n", "outside a decision"),
    (DECISIONS.replace("decided_by: acme-lead", "decided_by: Dana"), "not a role of the factory"),
    (DECISIONS + "Some prose the lead added.\n", "not key: value"),
])
def test_r2_4_decisions_md_must_be_only_readable_decisions(minimal, decisions, why):
    minimal.plan(decisions=decisions)
    assert why in failed_only(minimal, "no_product_decision")


def test_r2_4_a_plan_with_no_decisions_passes(minimal):
    minimal.plan(decisions="# Decisions\n\nNone yet.\n")
    assert minimal.check()[0] == 0


def test_r2_5_the_rules_own_example_glob_passes(project):
    project.plan(work_text=work_plan([ROWS[0].replace("posts/launch.md", "posts/**"), ROWS[1]]))
    code, out = project.check()
    assert code == 0, out


def test_a_factory_envelope_that_sets_nothing_fails(project):
    (project.root / "factories" / FACTORY / "factory.yaml").write_text(records.dump_yaml({"factory": FACTORY}))
    assert "sets no" in failed_only(project, "inside_envelope")


def test_an_unreadable_run_record_or_intake_fails_trusted_input(project):
    d = project.root / "factories" / FACTORY / "runs" / "2026-12"
    (d / "acme-lead-20261230T081000Z-bad1.md").write_bytes(b"---\n\xff\xfe: [\n---\n")
    assert "can't be read" in failed_only(project, "trusted_input")


def test_an_unreadable_intake_fails_trusted_input(project):
    (project.root / "factories" / FACTORY / "intake" / "orchestrator-20261230T079000Z-bad2.md").write_bytes(b"\xff\xfe")
    assert "can't be read" in failed_only(project, "trusted_input")


def test_request_hashes_must_match_the_frozen_files(project):
    project.request(hashes=[{"effect": "design", "hash": "ab" * 32}, {"effect": "work-plan", "hash": "cd" * 32}])
    assert "don't match" in failed_only(project, "plan_only")
