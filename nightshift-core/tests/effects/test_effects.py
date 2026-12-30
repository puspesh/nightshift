"""Each path of the effect steps, on fixtures (T5 done-when)."""

import json

import pytest

from nslib import NeedsOwner, NotFound, Refused, UsageError
from effects_support import HASH_A, HASH_B, fake_adapter, ledger, project  # noqa: F401 (fixtures)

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
    assert ev["effect_key"] == "repo=app;pr=42;head_commit=9f8e7d6"
    assert ev["key_fields"]["repo"] == "app"
    assert ev["approval"] == a and ev["approval_source"] == {"kind": "card", "id": "decision-1"}
    assert ev["hash"] == HASH_A and ev["executor"] == "lead"
    assert ev["source"] == {"kind": "ledger", "id": a}
    assert ev["pre_check"] == ["reviewed-head", "checks-passed"]  # from the core registry file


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
                             fields={"request": "r", "for": "effect", "approved_by": "owner",
                                     "policy_hash": HASH_A})
    else:
        a = project.approval(hash=h, **over)
    with pytest.raises(Refused) as e:
        intent_merge(project, a)
    assert reason in str(e.value)
    assert events(project, "intent") == []


def test_intent_refused_when_request_withdrawn(project, fake_adapter):
    a = project.approval()
    ledger.append(project.ctx("orchestrator"), "withdrawn", factory="dev", source={"kind": "file", "id": "r"},
                  hash=HASH_A, fields={"request": "dev-lead-20261230T090000Z-req1", "reason": "plan changed",
                          "policy_hash": HASH_A})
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
    project.set_factory({"actions": {"env_var_change": "auto"}})
    with pytest.raises(Refused, match="never auto"):
        project.run("orchestrator", "intent", "env_var_change", "--factory", "dev",
                    "--key", "variable=API_URL,target=site,request=dev-lead-20261230T090000Z-req1", "--content-hash", HASH_A, "--auto", project.policy_hash)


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
                    "--key", "variable=API_URL,target=site,request=dev-lead-20261230T090000Z-req1", "--content-hash", HASH_A, "--approval", a)["intent"]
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
    from effects_support import effects
    i = _done_merge(project)
    assert effects.suggest_check(project.ctx("reviewer"), i)["result"] == "verified"


# ---------------------------------------------------------------- crash recovery


def test_crash_between_done_and_log_found_by_recover(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    fake_adapter.merge(42, "9f8e7d6")  # acted, then crashed before `effect done`
    assert project.run("dev-lead", "open")["open"][0]["effect_id"] == i
    out = project.run("orchestrator", "recover", i)
    assert out["found"] is True
    done = events(project, "done")[0]
    assert done["recovered"] is True and done["evidence"]["object_id"] == "m" * 40
    assert done["acted_by"] == "dev-lead" and done["role"] == "orchestrator"
    assert project.run("dev-lead", "open")["unchecked"][0]["effect_id"] == i


def test_retry_on_open_key_exits_5_without_writing(project, fake_adapter):
    a = project.approval()
    first = intent_merge(project, a)["intent"]
    fake_adapter.merge(42, "9f8e7d6")
    with pytest.raises(NeedsOwner, match="run `effect recover` first") as e:
        intent_merge(project, a)
    assert e.value.result == {"open_intent": first}
    assert len(events(project)) == 2  # the approval and the first intent only


def test_crash_then_recover_then_retry_is_refused_as_done(project, fake_adapter):
    a = project.approval()
    first = intent_merge(project, a)["intent"]
    fake_adapter.merge(42, "9f8e7d6")
    project.run("dev-lead", "recover", first)
    with pytest.raises(Refused, match="already done"):
        intent_merge(project, a)


def test_crash_before_acting_recover_writes_not_done(project, fake_adapter):
    a = project.approval()
    first = intent_merge(project, a)["intent"]
    assert project.run("dev-lead", "recover", first)["found"] is False
    nd = events(project, "not-done")[0]
    assert nd["effect_id"] == first and nd["acted_by"] == "dev-lead"
    second = intent_merge(project, a)["intent"]
    assert [r["effect_id"] for r in project.run("dev-lead", "open")["open"]] == [second]
    with pytest.raises(Refused, match="already has a result"):
        project.run("dev-lead", "done", first, "--set", "note=x")
    with pytest.raises(Refused, match="never happened"):
        project.run("reviewer", "check", first, "--result", "verified", "--set", "note=x")


def test_crash_when_search_cant_tell_asks_owner(project, fake_adapter):
    first = intent_merge(project, project.approval())["intent"]
    fake_adapter.set(searchable=False)
    with pytest.raises(NeedsOwner, match="service down"):
        project.run("dev-lead", "recover", first)
    assert events(project, "not-done") == [] and events(project, "done") == []


def _post_intent(project, post="launch-1"):
    return project.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", f"post={post}",
                       "--content-hash", HASH_A, "--auto", project.policy_hash)["intent"]


def test_no_search_hook_owner_says_not_done(project):
    i = _post_intent(project)
    with pytest.raises(NeedsOwner, match="can't be searched"):
        project.run("dev-lead", "recover", i)
    with pytest.raises(NeedsOwner):
        _post_intent(project)
    with pytest.raises(Refused, match="only the orchestrator"):
        project.run("dev-lead", "not-done", i, "--source", "message:msg-9")
    with pytest.raises(UsageError, match="card or message"):
        project.run("orchestrator", "not-done", i, "--source", "file:x.md")
    with pytest.raises(UsageError):
        project.run("orchestrator", "not-done", i)
    out = project.run("orchestrator", "not-done", i, "--source", "message:msg-9")
    nd = events(project, "not-done")[0]
    assert nd["id"] == out["event"] and nd["source"] == {"kind": "message", "id": "msg-9"}
    assert _post_intent(project)  # the key is free again


def test_no_search_hook_owner_says_done(project):
    i = _post_intent(project)
    project.run("orchestrator", "done-by-owner", i, "--source", "message:msg-10",
                "--set", "url=https://social.example.com/p/1")
    with pytest.raises(Refused, match="already done"):
        _post_intent(project)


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
    from effects_support import effects
    assert effects.parse_source(text) == expected


def test_key_as_json(project, fake_adapter):
    out = intent_merge(project, project.approval(), key=json.dumps({"repo": "app", "pr": 42, "head_commit": "9f8e7d6"}))
    assert out["effect_key"] == "repo=app;pr=42;head_commit=9f8e7d6"


def test_pending_check_becomes_overdue(project, fake_adapter):
    from datetime import timedelta
    from effects_support import NOW, Ctx
    from effects_support import effects
    i = _done_merge(project)
    project.run("reviewer", "check", i, "--result", "pending-check", "--next-check-at", "2026-12-30T11:00:00Z",
                "--set", "note=x")
    later = Ctx(project.root, "dev-lead", now=NOW + timedelta(hours=2))
    assert effects.cli(["open"], later)["due"][0]["overdue"] is True


def test_failed_caller_checks_come_before_any_search_or_write(project, fake_adapter):
    a = project.approval()
    intent_merge(project, a)
    fake_adapter.merge(42, "9f8e7d6")
    with pytest.raises(Refused, match="may not carry out"):
        project.run("coder-1", "intent", "merge_code_pr", "--factory", "dev", "--key", KEY,
                    "--content-hash", HASH_A, "--auto", HASH_B)
    assert events(project, "done") == []


def test_chosen_adapter_missing_is_refused(project, monkeypatch, tmp_path):
    from nslib import NotEnabled
    from effects_support import effects
    monkeypatch.setattr(effects._adapters, "search_dirs", lambda role: [tmp_path / "nothing-here"])
    with pytest.raises(NotEnabled, match="not installed"):
        intent_merge(project, project.approval())
    assert events(project, "intent") == []


def test_verified_refused_when_content_differs(project, fake_adapter):
    i = intent_merge(project, project.approval())["intent"]
    project.run("dev-lead", "done", i, "--set", "content_hash=" + HASH_B)
    assert events(project, "done")[0]["content_matches"] is False
    with pytest.raises(Refused, match="not the content approved"):
        project.run("reviewer", "check", i, "--result", "verified", "--set", "note=x")
    project.run("reviewer", "check", i, "--result", "failed", "--set", "note=wrong content")


def test_hashes_entry_must_name_the_effect(project, fake_adapter):
    a = project.approval(hash=HASH_B, **{"for": "plan", "hashes": [{"effect": "publish_post", "hash": HASH_A}]})
    with pytest.raises(Refused, match="does not cover"):
        intent_merge(project, a)
    a2 = project.approval(hash=HASH_B, **{"for": "plan", "hashes": [{"hash": HASH_A}]})
    with pytest.raises(Refused, match="does not cover"):
        intent_merge(project, a2)


def test_same_variable_can_change_again_under_a_new_request(project):
    def change(req, h):
        a = project.approval(hash=h, request=req)
        i = project.run("orchestrator", "intent", "env_var_change", "--factory", "dev",
                        "--key", f"variable=API_URL,target=site,request={req}", "--content-hash", h,
                        "--approval", a)["intent"]
        project.run("orchestrator", "done-by-owner", i, "--source", "message:msg-1")
        return i
    change("dev-lead-20261230T090000Z-req1", HASH_A)
    assert change("dev-lead-20261230T100000Z-req2", HASH_B)  # the undo or a later change: its own key


def test_reviewer_that_recovers_may_still_check(project, fake_adapter):
    """Running recover only records what the search found; the actor stays the intent's writer."""
    i = intent_merge(project, project.approval())["intent"]
    fake_adapter.merge(42, "9f8e7d6")
    project.run("reviewer", "recover", i)
    with pytest.raises(Refused, match="carried out this effect"):
        project.run("dev-lead", "check", i, "--result", "verified", "--set", "note=x")
    out = project.run("reviewer", "check", i, "--result", "verified", "--set", "note=merge found")
    assert events(project, "verified")[0]["id"] == out["event"]


def test_same_pr_and_commit_in_two_repos_are_two_effects(project, fake_adapter):
    """repo is part of merge_code_pr's key, so two repos never share an effect key."""
    first = intent_merge(project, project.approval())
    other = intent_merge(project, project.approval(), key="pr=42,head_commit=9f8e7d6,repo=site")
    assert first["effect_key"] != other["effect_key"]
    with pytest.raises(UsageError, match="repo"):
        intent_merge(project, project.approval(), key="pr=42,head_commit=9f8e7d6")
