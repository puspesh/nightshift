"""S1 T3: status rebuild marks a waiting approval that a freeze holds (plan announcements v2, check 5).

The factory is real (type.yaml and factory.yaml), so the effect registry comes from nslib.effective:
a request with no effect type (one `for` a merge) is matched to its effect through the registry,
and the role that will write the intent through the entry's executor.
"""

import json

import pytest

from nslib.records import dump_yaml, join_front_matter

from ns_helpers import NOW, agent, request_body, write_agents

FREEZE_ID = "orchestrator-20261230T095000Z-fr01"
TYPE = {"type": "devtype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
        "services": {"required": ["code_host", "host"], "optional": []}, "mode": "hands-on",
        "lifetime": "always-on", "agents": {"dev-lead": {"kind": "lead", "lifetime": "persistent"}},
        "actions": {"merge_code_pr": "approval", "env_var_change": "approval"}, "triggers": [{"kind": "request"}]}


@pytest.fixture
def project(ns_root):
    tdir = ns_root / "factories" / "development" / "type"
    tdir.mkdir(parents=True)
    (tdir / "type.yaml").write_text(dump_yaml(TYPE))
    (ns_root / "factories" / "development" / "factory.yaml").write_text(dump_yaml({"factory": "development"}))
    write_agents(ns_root, [agent("orchestrator", "orchestrator", None, 1, thread="coordinator"),
                           agent("dev-lead", "lead", "development", 1),
                           agent("coder-1", "worker", "development")])
    return ns_root


def write_freeze(ns_root, holds, audience="factory:development", expires="2026-12-30T12:00:00Z"):
    d = ns_root / "announcements" / FREEZE_ID
    d.mkdir(parents=True)
    (d / "announcement.md").write_text(join_front_matter({
        "skill": "0.1.0", "written_at": "2026-12-30T09:50:00Z", "id": FREEZE_ID, "role": "orchestrator",
        "audience": audience, "text": "Changes are frozen.", "why": "A rollback is being checked.",
        "urgency": "urgent", "sent_at": "2026-12-30T09:50:00Z", "expires_at": expires, "request": None,
        "holds": holds}))


def merge_request(**over):
    """Shaped like a real merge approval: written by the orchestrator, for a merge, no effect type."""
    body = request_body(short="Merge T2, round 2", what="Merge PR 103 at its reviewed head", why="Reviewed",
                        blocks=[], **{"for": "merge"}, evidence=["pr:103"], undo="Revert PR")
    body.update(over)
    return body


def waiting_item(run, ns_root, write_file, body, role="dev-lead", now=NOW):
    path = write_file("req.md", join_front_matter(body))
    code, out = run("--role", role, "record", "write", "request", "--from", path)
    assert code == 0, out
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", out["id"], "--hash", "b" * 64)
    assert code == 0, out
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting", now=now)
    assert code == 0, out
    (item,) = json.loads((ns_root / "status" / "waiting.json").read_text())["items"]
    return item


@pytest.mark.parametrize("audience", ["all", "factory:development", "role:dev-lead", "role:orchestrator"])
def test_a_merge_request_with_no_effect_type_is_marked(project, run, write_file, audience):
    """The registry entry whose executor operation is the merge gives the type; its executor (a lead)
    gives the roles: the lead, and the orchestrator for the owner's own merge (executor who: owner, lead)."""
    write_freeze(project, ["merge_code_pr"], audience)
    item = waiting_item(run, project, write_file, merge_request(), role="orchestrator")
    assert item["for"] == "merge" and item["held_by_freeze"] is True


@pytest.mark.parametrize("audience", ["role:coder-1", "factory:website"])
def test_a_merge_request_is_not_marked_for_other_writers_or_factories(project, run, write_file, audience):
    write_freeze(project, ["merge_code_pr"], audience)
    assert "held_by_freeze" not in waiting_item(run, project, write_file, merge_request(), role="orchestrator")


@pytest.mark.parametrize("audience", ["all", "factory:development", "role:orchestrator"])
def test_an_owner_step_is_held_for_the_orchestrator_that_writes_its_intent(project, run, write_file, audience):
    write_freeze(project, ["env_var_change"], audience)
    assert waiting_item(run, project, write_file, request_body(effect_type="env_var_change"))["held_by_freeze"]


def test_an_owner_step_is_not_held_by_a_freeze_for_the_lead(project, run, write_file):
    write_freeze(project, ["env_var_change"], "role:dev-lead")
    assert "held_by_freeze" not in waiting_item(run, project, write_file, request_body(effect_type="env_var_change"))


def test_an_approval_with_several_hashes_is_marked_when_one_type_is_held(project, run, write_file):
    write_freeze(project, ["merge_code_pr"])
    body = request_body(hashes=[{"effect": "env_var_change", "hash": "b" * 64},
                                {"effect": "merge_code_pr", "hash": "c" * 64}])
    body.pop("hash")
    assert waiting_item(run, project, write_file, body)["held_by_freeze"] is True


@pytest.mark.parametrize("case", ["other type", "expired", "plan"])
def test_an_approval_the_freeze_does_not_hold_is_not_marked(project, run, write_file, case):
    write_freeze(project, ["env_var_change"] if case == "other type" else ["merge_code_pr"], "all",
                 expires="2026-12-30T09:59:00Z" if case == "expired" else "2026-12-30T12:00:00Z")
    body = merge_request(**({"for": "plan"} if case == "plan" else {}))
    assert "held_by_freeze" not in waiting_item(run, project, write_file, body)


def test_the_mark_goes_when_the_freeze_expires(project, run, write_file):
    write_freeze(project, ["merge_code_pr"])
    assert waiting_item(run, project, write_file, merge_request())["held_by_freeze"] is True
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting", now="2026-12-30T12:00:00Z")
    assert code == 0, out
    (item,) = json.loads((project / "status" / "waiting.json").read_text())["items"]
    assert "held_by_freeze" not in item


def test_a_factory_with_no_registry_falls_back_to_the_request(ns_root, run, write_file):
    """No factory folder: the request's own effect type and role still count."""
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 1)])
    write_freeze(ns_root, ["env_var_change"], "role:dev-lead")
    assert waiting_item(run, ns_root, write_file, request_body(effect_type="env_var_change"))["held_by_freeze"]
