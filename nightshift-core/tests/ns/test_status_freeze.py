"""S1 T3: status rebuild marks a waiting approval that a freeze holds (plan announcements v2, check 5)."""

import json

import pytest

from nslib.records import join_front_matter

from ns_helpers import NOW, request_body

FREEZE_ID = "orchestrator-20261230T095000Z-fr01"


def write_freeze(ns_root, holds, audience="factory:development", expires="2026-12-30T12:00:00Z"):
    d = ns_root / "announcements" / FREEZE_ID
    d.mkdir(parents=True)
    (d / "announcement.md").write_text(join_front_matter({
        "skill": "0.1.0", "written_at": "2026-12-30T09:50:00Z", "id": FREEZE_ID, "role": "orchestrator",
        "audience": audience, "text": "Changes are frozen.", "why": "A rollback is being checked.",
        "urgency": "urgent", "sent_at": "2026-12-30T09:50:00Z", "expires_at": expires, "request": None,
        "holds": holds}))


def waiting_item(run, ns_root, write_file, now=NOW, **over):
    body = request_body(**over)
    if "hashes" in over:
        body.pop("hash")
    path = write_file("req.md", join_front_matter(body))
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", path)
    assert code == 0, out
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", out["id"], "--hash", "b" * 64)
    assert code == 0, out
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting", now=now)
    assert code == 0, out
    (item,) = json.loads((ns_root / "status" / "waiting.json").read_text())["items"]
    return item


@pytest.mark.parametrize("audience", ["all", "factory:development", "role:dev-lead"])
def test_a_held_approval_is_marked(run, ns_root, write_file, audience):
    write_freeze(ns_root, ["env_var_change"], audience)
    assert waiting_item(run, ns_root, write_file, effect_type="env_var_change")["held_by_freeze"] is True


def test_an_approval_with_several_hashes_is_marked_when_one_type_is_held(run, ns_root, write_file):
    write_freeze(ns_root, ["merge_code_pr"])
    item = waiting_item(run, ns_root, write_file,
                        hashes=[{"effect": "env_var_change", "hash": "b" * 64},
                                {"effect": "merge_code_pr", "hash": "c" * 64}])
    assert item["held_by_freeze"] is True


@pytest.mark.parametrize("case", ["other type", "other factory", "other role", "expired", "no type"])
def test_an_approval_the_freeze_does_not_hold_is_not_marked(run, ns_root, write_file, case):
    audience = {"other factory": "factory:website", "other role": "role:coder-1"}.get(case, "all")
    holds = ["merge_code_pr"] if case == "other type" else ["env_var_change"]
    write_freeze(ns_root, holds, audience, expires="2026-12-30T09:59:00Z" if case == "expired" else
                 "2026-12-30T12:00:00Z")
    over = {} if case == "no type" else {"effect_type": "env_var_change"}
    assert "held_by_freeze" not in waiting_item(run, ns_root, write_file, **over)


def test_the_mark_goes_when_the_freeze_expires(run, ns_root, write_file):
    write_freeze(ns_root, ["env_var_change"])
    assert waiting_item(run, ns_root, write_file, effect_type="env_var_change")["held_by_freeze"] is True
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting", now="2026-12-30T12:00:00Z")
    assert code == 0, out
    (item,) = json.loads((ns_root / "status" / "waiting.json").read_text())["items"]
    assert "held_by_freeze" not in item
