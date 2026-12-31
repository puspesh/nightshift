"""Approving a plan under a rule (plan approval-rules v3, T3): acceptance check 3 and the sample half of 4.

``ledger append approval`` with ``approved_by: AR-n`` is accepted only from the orchestrator, for a plan,
under a rule in force now, with every condition passed and ``conditions`` listing each of the rule's
conditions and fixed exclusions; it cites the rule file, and marks every Nth approval ``sampled``.
``tasks from-plan`` counts such an approval when the rule was active at its time. The project is the one
test_rules.py builds (rule AR-1 in force, a frozen card plan that passes every condition, two reviews);
every value is made up.
"""

from __future__ import annotations

import json

import pytest

from test_rules import FACTORY, PLAN, REQUEST, SLUG, Project
from nslib import ledger, records

RULE_FILE = "file:rules/AR-1.md"


@pytest.fixture
def project(ns_root, capsys):
    return Project(ns_root, capsys)


def checked(p):
    code, out = p.check()
    assert code == 0, out
    return out["conditions"]


def hashes(p):
    return records.read(p.root / "requests" / f"{REQUEST}.md")[0]["hashes"]


def approve(p, role="orchestrator", conditions=None, source=RULE_FILE, request=REQUEST, factory=FACTORY,
            now="2026-12-30T10:00:00Z", **extra):
    body = {"request": request, "for": "plan", "approved_by": "AR-1", "hashes": hashes(p),
            "conditions": checked(p) if conditions is None else conditions, **extra}
    f = p.root.parent / "approval-body.md"
    f.write_text(records.join_front_matter(body))
    args = ["ledger", "append", "approval", "--factory", factory, "--hash", hashes(p)[-1]["hash"], "--from", str(f)]
    if source is not None:
        args += ["--source", source]
    return p.run(*args, role=role, now=now)


def event(p, eid):
    return next(e for e in ledger.events(p.root, kind="approval") if e["id"] == eid)


# --------------------------------------------------------------------------
# what the ledger accepts


def test_a_valid_approval_under_a_rule_is_written(project):
    code, out = approve(project)
    assert code == 0, out
    ev = event(project, out["id"])
    assert ev["approved_by"] == "AR-1" and ev["for"] == "plan" and ev["role"] == "orchestrator"
    assert ev["source"] == {"kind": "file", "id": "rules/AR-1.md"}
    assert [c["name"] for c in ev["conditions"]] == [c["name"] for c in checked(project)]
    assert ev["sampled"] is False


def test_the_source_defaults_to_the_rule_file(project):
    code, out = approve(project, source=None)
    assert code == 0, out
    assert event(project, out["id"])["source"] == {"kind": "file", "id": "rules/AR-1.md"}


@pytest.mark.parametrize("role", ["acme-lead", "reviewer-1", "coder-1"])
def test_only_the_orchestrator(project, role):
    code, out = approve(project, role=role)
    assert code == 3, out


@pytest.mark.parametrize("for_", ["merge", "effect", "change"])
def test_only_for_a_plan(project, for_):
    code, out = approve(project, **{"for": for_})
    assert code == 3 and "plans only" in out["error"]["message"], out


@pytest.mark.parametrize("changes", [{"status": "suspended"}, {"status": "revoked"}, {"expires": "2026-12-29"}])
def test_not_under_a_rule_that_isnt_active_now(project, changes):
    conditions = checked(project)
    project.rule(in_force=True, **changes)
    code, out = approve(project, conditions=conditions)
    assert code == 3, out
    assert not ledger.events(project.root, kind="approval")


def test_not_under_a_suspended_rule(project):
    conditions = checked(project)
    assert project.run("rule", "suspend", "--rule", "AR-1", "--reason", "a bad outcome",
                       "--source", "message:cmsg_01Owner")[0] == 0
    code, out = approve(project, conditions=conditions)
    assert code == 3, out


def test_not_with_a_condition_that_fails_now(project):
    """The plan grew past max_size after rule check ran: the conditions given say pass, rule check now fails."""
    conditions = checked(project)
    from test_rules import ROWS, work_plan
    project.plan(work_text=work_plan(rows=[ROWS[0].replace("| S |", "| L |"), ROWS[1]]))
    code, out = approve(project, conditions=conditions)
    assert code == 3 and "max_size" in out["error"]["message"], out


def test_not_with_a_condition_listed_as_failed(project):
    conditions = checked(project)
    conditions[0] = dict(conditions[0], result="fail")
    code, out = approve(project, conditions=conditions)
    assert code in (2, 3), out
    assert not ledger.events(project.root, kind="approval")


@pytest.mark.parametrize("drop", ["max_size", "reviewer", "plan_only", "no_product_decision", "no_policy_change"])
def test_not_with_a_condition_or_exclusion_missing(project, drop):
    conditions = [c for c in checked(project) if c["name"] != drop]
    code, out = approve(project, conditions=conditions)
    assert code == 3 and drop in out["error"]["message"], out


def test_not_with_a_condition_listed_twice_or_unknown(project):
    conditions = checked(project)
    code, out = approve(project, conditions=conditions + [conditions[0]])
    assert code == 3, out
    code, out = approve(project, conditions=conditions + [{"name": "made_up", "result": "pass", "evidence": "x"}])
    assert code == 3 and "made_up" in out["error"]["message"], out


def test_not_citing_the_owner_or_another_factory(project):
    code, out = approve(project, source="card:dec_01Example", option="Approve")
    assert code == 3 and "rules/AR-1.md" in out["error"]["message"], out
    code, out = approve(project, factory="example-site")
    assert code in (3, 4), out
    assert not ledger.events(project.root, kind="approval")


def test_sampled_is_never_given_and_conditions_only_under_a_rule(project):
    code, out = approve(project, sampled=True)
    assert code == 3, out
    f = project.root.parent / "owner.md"
    f.write_text(records.join_front_matter({"request": REQUEST, "for": "plan", "approved_by": "owner",
                                            "hashes": hashes(project), "option": "Approve",
                                            "conditions": checked(project)}))
    code, out = project.run("ledger", "append", "approval", "--factory", FACTORY, "--source", "card:dec_01Example",
                            "--hash", hashes(project)[-1]["hash"], "--from", str(f))
    assert code == 3 and "conditions" in out["error"]["message"], out
    code, out = project.run("ledger", "append", "answer", "--factory", FACTORY, "--source", "message:cmsg_01X",
                            "--set", f"request={REQUEST}", "--set", "answer=yes", "--set", "approved_by=AR-1")
    assert code == 3, out


# --------------------------------------------------------------------------
# the sample (half of check 4)


def test_every_nth_approval_is_sampled(project):
    """AR-1's sample is 5: the 5th and 10th approvals under it are sampled, the others not."""
    marks = []
    for _ in range(10):
        code, out = approve(project)
        assert code == 0, out
        marks.append(event(project, out["id"])["sampled"])
    assert marks == [False] * 4 + [True] + [False] * 4 + [True]


# --------------------------------------------------------------------------
# tasks from-plan


def from_plan(p, now="2026-12-30T10:30:00Z"):
    frozen = p.root / "factories" / FACTORY / "plans" / SLUG / "v1" / "work-plan.md"
    return p.run("tasks", "from-plan", "--factory", FACTORY, "--plan", str(frozen), "--slug", SLUG,
                 "--version", "1", "--lead-number", "1", role="acme-lead", now=now)


def test_from_plan_takes_an_approval_under_an_active_rule(project):
    code, out = from_plan(project)
    assert code == 3, out  # hands-on: it needs an approval
    aid = approve(project)[1]["id"]
    code, out = from_plan(project)
    assert code == 0, out
    assert out["approval"] == aid and out["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"]


def test_from_plan_refuses_one_under_a_rule_suspended_before_it(project):
    """An approval under AR-1 at 10:10; a suspension recorded at 10:05, before it, voids it for from-plan."""
    aid = approve(project, now="2026-12-30T10:10:00Z")[1]["id"]
    ev = event(project, aid)
    ctx = records.make_ctx(project.root, role="orchestrator", now=records.parse_time("2026-12-30T10:05:00Z"))
    ledger.append(ctx, "rule", factory=None, source={"kind": "message", "id": "cmsg_01Owner"}, hash="b" * 64,
                  fields={"rule": "AR-1", "action": "suspended", "reason": "a bad outcome"})
    assert records.parse_time(ev["written_at"]) > records.parse_time("2026-12-30T10:05:00Z")
    code, out = from_plan(project)
    assert code == 3 and "no approval event matches" in out["error"]["message"], out
    assert not (project.root / "factories" / FACTORY / "tasks").exists()


def test_from_plan_keeps_one_given_before_a_later_suspension(project):
    aid = approve(project)[1]["id"]
    assert project.run("rule", "suspend", "--rule", "AR-1", "--reason", "a later bad outcome",
                       "--source", "message:cmsg_01Owner", now="2026-12-30T10:20:00Z")[0] == 0
    code, out = from_plan(project)
    assert code == 0 and out["approval"] == aid, out


def test_from_plan_refuses_one_past_the_rules_expiry(project):
    aid = approve(project)[1]["id"]
    rule = project.root / "rules" / "AR-1.md"
    fields, body = records.read(rule)
    rule.write_text(records.join_front_matter({**fields, "expires": "2026-12-29"}, body))
    code, out = from_plan(project)
    assert code == 3, out
    assert json.dumps(out).count(aid) == 0
