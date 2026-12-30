"""Each path of the effect steps, on fixtures (T5 done-when)."""

import json

import pytest

from nslib import NeedsOwner, NotFound, Refused, UsageError
from nslib import ledger

from conftest import HASH_A, HASH_B, make_rules, MERGE

KEY = "pr=42,head_commit=9f8e7d6,repo=app"


def intent_merge(project, approval, role="dev-lead", key=KEY, h=HASH_A):
    return project.run(role, "intent", "merge_code_pr", "--factory", "dev", "--key", key,
                       "--content-hash", h, "--approval", approval)


def events(project, kind=None):
    return ledger.events(project.root, kind=kind)


# ---------------------------------------------------------------- intent


def test_intent_with_approval_writes_event(project, fake_adapter):
    a = project.approval()
    out = intent_merge(project, a)
    assert out["policy_hash"] == project.policy_hash
    ev = events(project, "intent")[0]
    assert ev["id"] == out["intent"] == ev["effect_id"]
    assert ev["effect_key"] == "pr=42;head_commit=9f8e7d6"
    assert ev["key_fields"]["repo"] == "app"
    assert ev["approval"] == a and ev["approval_source"] == {"kind": "card", "id": "decision-1"}
    assert ev["hash"] == HASH_A and ev["executor"] == "lead"
    assert ev["source"] == {"kind": "pr", "pr": 42, "commit": "9f8e7d6"}
    assert ev["pre_check"] == ["reviewed-head"]


@pytest.mark.parametrize(
    "over, reason",
    [
        ({"hash": HASH_B}, "content hash"),
        ({"approved_by": "AR-1"}, "only the owner"),
        ({"role": "dev-lead"}, "not written by the orchestrator"),
        ({"for": "change"}, "not an effect"),
        ({"source": {"kind": "file", "id": "x.md"}}, "no card, message or PR"),
        ({"factory": "content"}, "factory 'content'"),
    ],
)
def test_intent_refused_on_bad_approval(project, fake_adapter, over, reason):
    h = over.pop("hash", HASH_A)
    if "factory" in over:
        factory = over.pop("factory")
        a, _ = ledger.append(project.ctx("orchestrator"), "approval", factory=factory,
                             source={"kind": "card", "id": "d"}, hash=h,
                             fields={"request": "r", "for": "effect", "approved_by": "owner"})
    else:
        a = project.approval(hash=h, **over)
    with pytest.raises(Refused) as e:
        intent_merge(project, a)
    assert reason in str(e.value)
    assert events(project, "intent") == []


def test_intent_refused_when_request_withdrawn(project, fake_adapter):
    a = project.approval()
    ledger.append(project.ctx("orchestrator"), "withdrawn", factory="dev", source={"kind": "file", "id": "r"},
                  hash=HASH_A, fields={"request": "dev-lead-20261230T090000Z-req1", "reason": "plan changed"})
    with pytest.raises(Refused, match="withdrawn"):
        intent_merge(project, a)


def test_approval_covering_several_effect_hashes(project, fake_adapter):
    a = project.approval(hash=HASH_B, **{"for": "plan", "hashes": [{"effect": "merge_code_pr", "hash": HASH_A}]})
    assert intent_merge(project, a)["intent"]


def test_intent_missing_approval(project, fake_adapter):
    with pytest.raises(Refused, match="no ledger event"):
        intent_merge(project, "orchestrator-20261230T090000Z-zzzz")


def test_intent_wrong_role_kind(project, fake_adapter):
    with pytest.raises(Refused, match="may not carry out"):
        intent_merge(project, project.approval(), role="reviewer")


def test_intent_key_must_have_registry_fields(project, fake_adapter):
    with pytest.raises(UsageError, match="head_commit"):
        intent_merge(project, project.approval(), key="pr=42")


def test_adapter_pre_check_refuses(project, fake_adapter):
    fake_adapter.set(refuse=["head moved since review"])
    with pytest.raises(Refused, match="adapter: head moved"):
        intent_merge(project, project.approval())


def test_unknown_effect_type(project):
    with pytest.raises(Refused, match="not in this factory's registry"):
        project.run("dev-lead", "intent", "send_email", "--factory", "dev", "--key", "x=1",
                    "--content-hash", HASH_A, "--approval", project.approval())


def test_auto_needs_current_policy_and_auto_action(project):
    ok = project.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", "post=launch-1",
                     "--content-hash", HASH_A, "--auto", project.policy_hash)
    assert events(project, "intent")[0]["auto_policy"] == project.policy_hash
    assert ok["intent"]
    with pytest.raises(Refused, match="not the one in force"):
        project.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", "post=launch-2",
                    "--content-hash", HASH_A, "--auto", HASH_B)
    with pytest.raises(Refused, match="not an auto action"):
        project.run("dev-lead", "intent", "merge_code_pr", "--factory", "dev", "--key", KEY,
                    "--content-hash", HASH_A, "--auto", project.policy_hash)


def test_never_auto_wins_over_actions(project):
    project.set_rules(make_rules(actions={"env_var_change": "auto"}))
    with pytest.raises(Refused, match="never auto"):
        project.run("orchestrator", "intent", "env_var_change", "--factory", "dev",
                    "--key", "variable=API_URL,target=site", "--content-hash", HASH_A, "--auto", project.policy_hash)


def test_exactly_one_basis(project):
    with pytest.raises(UsageError):
        project.run("dev-lead", "intent", "merge_code_pr", "--factory", "dev", "--key", KEY,
                    "--content-hash", HASH_A)


# ---------------------------------------------------------------- done


def test_done_records_evidence_by_the_intent_writer(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    with pytest.raises(Refused, match="only dev-lead"):
        project.run("coder-1", "done", i, "--set", "object_id=abc")
    out = project.run("dev-lead", "done", i, "--set", "object_id=" + "m" * 40, "--set", "url=https://code.example/pr/42")
    assert out["content_matches"] is True
    done = events(project, "done")[0]
    assert done["effect_id"] == i and done["evidence"]["object_id"] == "m" * 40
    assert done["source"] == {"kind": "url", "url": "https://code.example/pr/42"}
    with pytest.raises(Refused, match="already has a result"):
        project.run("dev-lead", "done", i, "--set", "note=again")


def test_done_needs_evidence(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    with pytest.raises(UsageError, match="evidence"):
        project.run("dev-lead", "done", i)


def test_done_flags_different_content(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    out = project.run("dev-lead", "done", i, "--set", "content_hash=" + HASH_B)
    assert out["content_matches"] is False


def test_done_by_owner_path(project):
    a = project.approval()
    i = project.run("orchestrator", "intent", "env_var_change", "--factory", "dev",
                    "--key", "variable=API_URL,target=site", "--content-hash", HASH_A, "--approval", a)["intent"]
    assert events(project, "intent")[0]["executor"] == "owner"
    with pytest.raises(Refused, match="done-by-owner"):
        project.run("orchestrator", "done", i, "--set", "note=x")
    with pytest.raises(Refused, match="only the orchestrator"):
        project.run("dev-lead", "done-by-owner", i, "--source", "message:msg-7")
    out = project.run("orchestrator", "done-by-owner", i, "--source", "message:msg-7")
    ev = events(project, "done-by-owner")[0]
    assert ev["id"] == out["event"] and ev["source"] == {"kind": "message", "id": "msg-7"}
    # the lead checks it (env_var_change's checker), the orchestrator is not barred: the owner acted
    project.run("dev-lead", "check", i, "--result", "verified", "--set", "note=next deploy has it")


# ---------------------------------------------------------------- check


def _done_merge(project):
    i = intent_merge(project, project.approval())["intent"]
    project.run("dev-lead", "done", i, "--set", "object_id=" + "m" * 40)
    return i


def test_check_by_someone_else(project, fake_adapter):
    i = _done_merge(project)
    with pytest.raises(Refused, match="may not check"):
        project.run("dev-lead", "check", i, "--result", "verified", "--set", "note=x")
    with pytest.raises(Refused, match="checked by a reviewer"):
        project.run("coder-2", "check", i, "--result", "verified", "--set", "note=x")
    out = project.run("reviewer", "check", i, "--result", "verified", "--set", "object_id=" + "m" * 40)
    ev = events(project, "verified")[0]
    assert ev["checker"] == "reviewer" and ev["effect_id"] == i and out["event"] == ev["id"]
    with pytest.raises(Refused, match="already checked"):
        project.run("reviewer", "check", i, "--result", "failed", "--set", "note=x")


def test_check_before_done_is_refused(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    with pytest.raises(Refused, match="no done event"):
        project.run("reviewer", "check", i, "--result", "verified", "--set", "note=x")


def test_pending_then_final(project, fake_adapter):
    i = _done_merge(project)
    with pytest.raises(UsageError, match="needs --next-check-at"):
        project.run("reviewer", "check", i, "--result", "pending-check", "--set", "note=deploy running")
    with pytest.raises(UsageError, match="future"):
        project.run("reviewer", "check", i, "--result", "pending-check", "--next-check-at", "2026-12-30T09:00:00Z",
                    "--set", "note=x")
    project.run("reviewer", "check", i, "--result", "pending-check", "--next-check-at", "2026-12-30T13:00:00+02:00",
                "--set", "note=deploy running")
    due = project.run("reviewer", "open")["due"]
    assert due[0]["effect_id"] == i and due[0]["overdue"] is False
    project.run("reviewer", "check", i, "--result", "unverifiable", "--set", "note=logs gone")
    assert project.run("reviewer", "open") == {"open": [], "unchecked": [], "due": []}


def test_pending_time_is_stored_in_utc(project, fake_adapter):
    i = _done_merge(project)
    project.run("reviewer", "check", i, "--result", "pending-check", "--next-check-at", "2026-12-30T20:00:00+08:00",
                "--set", "note=x")
    assert events(project, "pending-check")[0]["next_check_at"] == "2026-12-30T12:00:00Z"


def test_failed_check_moves_auto_action_back(project):
    i = project.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", "post=launch-1",
                    "--content-hash", HASH_A, "--auto", project.policy_hash)["intent"]
    project.run("dev-lead", "done", i, "--set", "url=https://social.example.com/p/1")
    out = project.run("reviewer", "check", i, "--result", "failed", "--set", "status_code=404")
    assert out["move_back"] == "publish_post" and out["urgency"] == "now"


def test_failed_check_on_approval_action_has_nothing_to_move(project, fake_adapter):
    i = _done_merge(project)
    out = project.run("reviewer", "check", i, "--result", "failed", "--set", "note=merged wrong commit")
    assert out["move_back"] is None


def test_suggest_check_from_adapter(project, fake_adapter):
    from nslib import effects
    i = _done_merge(project)
    assert effects.suggest_check(project.root, i)["result"] == "verified"


# ---------------------------------------------------------------- crash recovery


def test_crash_between_done_and_log_found_by_recover(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    fake_adapter.merge(42, "9f8e7d6")  # acted, then crashed before `effect done`
    assert project.run("dev-lead", "open")["open"][0]["effect_id"] == i
    out = project.run("dev-lead", "recover", i)
    assert out["found"] is True
    done = events(project, "done")[0]
    assert done["recovered"] is True and done["evidence"]["object_id"] == "m" * 40
    assert project.run("dev-lead", "open")["unchecked"][0]["effect_id"] == i


def test_crash_then_retry_intent_finds_it_done(project, fake_adapter):
    a = project.approval()
    intent_merge(project, a)
    fake_adapter.merge(42, "9f8e7d6")
    with pytest.raises(Refused, match="already done"):
        intent_merge(project, a)
    assert len(events(project, "done")) == 1
    assert len(events(project, "intent")) == 1


def test_crash_before_acting_retry_replaces_intent(project, fake_adapter):
    a = project.approval()
    first = intent_merge(project, a)["intent"]
    assert project.run("dev-lead", "recover", first)["found"] is False
    second = intent_merge(project, a)
    assert second["replaces"] == first
    assert [r["effect_id"] for r in project.run("dev-lead", "open")["open"]] == [second["intent"]]
    with pytest.raises(Refused, match="replaced"):
        project.run("dev-lead", "done", first, "--set", "note=x")


def test_crash_when_search_cant_tell_asks_owner(project, fake_adapter):
    a = project.approval()
    first = intent_merge(project, a)["intent"]
    fake_adapter.set(searchable=False)
    with pytest.raises(NeedsOwner):
        project.run("dev-lead", "recover", first)
    with pytest.raises(NeedsOwner, match="owner decides"):
        intent_merge(project, a)


def test_crash_with_no_search_hook_asks_owner(project):
    i = project.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", "post=launch-1",
                    "--content-hash", HASH_A, "--auto", project.policy_hash)["intent"]
    with pytest.raises(NeedsOwner, match="can't be searched"):
        project.run("dev-lead", "recover", i)
    with pytest.raises(NeedsOwner):
        project.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", "post=launch-1",
                    "--content-hash", HASH_A, "--auto", project.policy_hash)


# ---------------------------------------------------------------- misc


def test_unknown_intent(project):
    with pytest.raises(NotFound):
        project.run("dev-lead", "done", "dev-lead-20261230T000000Z-none", "--set", "note=x")


def test_bad_subcommand(project):
    with pytest.raises(UsageError):
        project.run("dev-lead", "frobnicate")
    with pytest.raises(UsageError):
        project.run("dev-lead")


@pytest.mark.parametrize("text, expected", [
    ("pr:42@9f8e7d6", {"kind": "pr", "pr": 42, "commit": "9f8e7d6"}),
    ("message:msg-1", {"kind": "message", "id": "msg-1"}),
    ("url:https://x.example/a:b", {"kind": "url", "url": "https://x.example/a:b"}),
])
def test_parse_source(text, expected):
    from nslib import effects
    assert effects.parse_source(text) == expected


def test_key_as_json(project, fake_adapter):
    out = intent_merge(project, project.approval(), key=json.dumps({"pr": 42, "head_commit": "9f8e7d6"}))
    assert out["effect_key"] == "pr=42;head_commit=9f8e7d6"


def test_pending_check_becomes_overdue(project, fake_adapter):
    from datetime import timedelta
    from conftest import NOW, Ctx
    from nslib import effects
    i = _done_merge(project)
    project.run("reviewer", "check", i, "--result", "pending-check", "--next-check-at", "2026-12-30T11:00:00Z",
                "--set", "note=x")
    later = Ctx(project.root, "dev-lead", now=NOW + timedelta(hours=2))
    assert effects.cli(["open"], later)["due"][0]["overdue"] is True
