"""The steward's core checks, steward run and the schedule wake (T13).

Each check has a fixture that trips it and one that passes. The project is
made up (steward_support.py): one factory, ``dev``, a fake code host and the
real task files adapter.
"""
import json
from pathlib import Path

import pytest

from steward_support import ADDRESS, DEV, FAKES, NOW, code_host, commit, ctx, event, make_project, sha

from nslib import CheckFailed, Refused, UsageError, records, steward


def only(root, name, **kw):
    checks, flags, extra = steward.run_checks(ctx(root), [name], **kw)
    assert [c["check"] for c in checks] == [name]
    return checks[0], flags, extra


# --------------------------------------------------------------------------
# commits
# --------------------------------------------------------------------------

def main_with(*extra):
    """base <- m1 (merge of feature f1) <- extra commits on the default branch."""
    return [
        commit(sha("1"), [], "2026-12-28T10:00:00Z"),
        commit(sha("f"), [sha("1")], "2026-12-28T11:00:00Z", {"Nightshift-Run": "coder-1-x"}),
        commit(sha("2"), [sha("1"), sha("f")], "2026-12-28T12:00:00Z"),
        *extra,
    ]


def test_commits_flags_a_merge_with_no_ledger_event(project):
    code_host(project, main_with())
    entry, flags, _ = only(project, "commits")
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == ["merge on app's default branch with no ledger event"]
    assert sha("2") in flags[0]["evidence"] and flags[0]["factory"] == "dev"


def test_commits_pass_when_the_ledger_names_the_merge(project):
    code_host(project, main_with())
    event(project, "done", role="dev-lead", source=f"pr:12@{sha('f')}",
          fields={"effect_type": "merge_code_pr", "effect_key": "pr-12", "effect_id": "dev-lead-20261228T120000Z-abcd",
                  "evidence": {"merge_sha": sha("2")}})
    entry, flags, _ = only(project, "commits")
    assert (entry["result"], flags) == ("pass", [])


def test_an_owner_merge_approval_explains_its_merge(project):
    code_host(project, main_with())
    event(project, "approval", source=f"pr:12@{sha('2')[:12]}",
          fields={"for": "plan", "request": "dev-lead-20261228T090000Z-abcd", "approved_by": "owner"})
    assert only(project, "commits")[1] == []


def test_an_intent_alone_explains_nothing(project):
    code_host(project, main_with())
    event(project, "intent", role="dev-lead", source=f"pr:12@{sha('2')}",
          fields={"effect_type": "merge_code_pr", "effect_key": "pr-12", "auto_policy": "b" * 64})
    assert len(only(project, "commits")[1]) == 1


def test_commits_flag_an_agent_commit_pushed_straight_to_main(project):
    code_host(project, main_with(
        commit(sha("3"), [sha("2")], "2026-12-29T09:00:00Z", {"Nightshift-Run": "coder-2-y", "Nightshift-Role": "coder"}),
        commit(sha("4"), [sha("3")], "2026-12-29T10:00:00Z"),  # the owner's own commit: fine
    ))
    event(project, "done-by-owner", source="message:msg-1",
          fields={"effect_type": "merge_code_pr", "effect_key": "pr-12", "effect_id": "dev-lead-20261228T120000Z-abcd",
                  "evidence": {"object_id": sha("2"), "note": "merged by the owner"}})
    flags = only(project, "commits")[1]
    assert [f["what"] for f in flags] == ["agent commit pushed straight to app's default branch"]
    assert "coder-2-y" in flags[0]["evidence"]


def test_free_text_or_another_events_commit_explains_no_merge(project):
    code_host(project, main_with())
    event(project, "hand-off", source="file:report.md",
          fields={"intake": "orchestrator-20261228T130000Z-abcd", "to_factory": "dev", "note": f"merged {sha('2')[:7]}"})
    event(project, "done", role="dev-lead", source="file:x.md",
          fields={"effect_type": "merge_code_pr", "effect_key": "pr-12", "effect_id": "dev-lead-20261228T120000Z-abcd",
                  "evidence": {"note": f"merged as {sha('2')}"}})
    event(project, "approval", source=f"pr:12@{sha('2')}",
          fields={"for": "plan", "request": "dev-lead-20261228T090000Z-abcd", "approved_by": "someone-else"})
    assert [f["what"] for f in only(project, "commits")[1]] == ["merge on app's default branch with no ledger event"]


def test_a_full_commit_id_must_match_exactly(project):
    code_host(project, main_with())
    near = sha("2")[:39] + "0"
    event(project, "done", role="dev-lead", source="file:x.md",
          fields={"effect_type": "merge_code_pr", "effect_key": "pr-12", "effect_id": "dev-lead-20261228T120000Z-abcd",
                  "evidence": {"merge_sha": near}})
    assert len(only(project, "commits")[1]) == 1


def test_a_cut_short_commit_log_is_said(project):
    code_host(project, [])
    data = json.loads((project.parent / "code-host.json").read_text())
    data["truncated"] = True
    (project.parent / "code-host.json").write_text(json.dumps(data))
    assert "cut short" in only(project, "commits")[0]["detail"]


def test_a_malformed_adapter_answer_is_a_flag_not_a_crash(project):
    code_host(project, ["not a commit"])
    entry, flags, _ = only(project, "commits")
    assert entry["result"] == "error" and flags[0]["what"] == "the commits check couldn't run"
    out = steward.cli(["run"], ctx(project))
    assert (project / out["report"]).is_file()


def test_commits_skip_a_factory_with_no_code_host(project, monkeypatch):
    import nslib
    cfg = nslib.effective.cli(["effective", "--factory", "dev"], ctx(project))["effective"]
    cfg["services"] = {"required": ["task_store"]}
    cfg["tools"] = {}
    entry, flags, _ = only(project, "commits")
    assert entry["result"] == "skipped" and flags == []


def test_commits_say_so_when_the_adapter_has_no_commit_log(project, monkeypatch):
    man = FAKES / "code_host" / "fakehost" / "adapter.yaml"
    monkeypatch.setattr(steward.adapters, "manifest",
                        lambda folder: {**records.parse_yaml(man.read_text()), "operations": ["pr_state"]})
    entry, flags, _ = only(project, "commits")
    assert entry["result"] == "skipped" and "can't read the commit log" in entry["detail"] and flags == []


def test_a_code_host_failure_is_a_flag(project):
    code_host(project, down=True)
    entry, flags, _ = only(project, "commits")
    assert entry["result"] == "flag" and "couldn't read app's commit log" in flags[0]["what"]
    assert flags[0]["evidence"].startswith("outside_failure")


# --------------------------------------------------------------------------
# approvals
# --------------------------------------------------------------------------

def approval(root, source, now=NOW, **over):
    return event(root, "approval", source=source, now=now, fields={
        "for": "merge", "request": "dev-lead-20261229T090000Z-abcd", "approved_by": "owner", **over})


def test_approvals_flag_a_merge_the_code_host_doesnt_show(project):
    code_host(project, prs={"12": {"state": "open", "merged": False, "merge_sha": None, "head_sha": sha("f")}})
    approval(project, f"pr:12@{sha('2')}")
    entry, flags, extra = only(project, "approvals")
    assert entry["result"] == "flag" and "a merge the code host doesn't show" in flags[0]["what"]
    assert extra["to_confirm"] == []


def test_approvals_pass_a_merge_the_code_host_shows(project):
    code_host(project, prs={"12": {"state": "merged", "merged": True, "merge_sha": sha("2"), "head_sha": sha("f")}})
    approval(project, f"pr:12@{sha('2')[:7]}")
    assert only(project, "approvals")[:2] == ({"check": "approvals", "result": "pass",
                                               "detail": "1 approval(s) re-checked"}, [])


def test_approvals_list_cards_and_messages_to_confirm(project):
    eid = approval(project, "card:dec-1")
    entry, flags, extra = only(project, "approvals")
    assert flags == [] and [t["event"] for t in extra["to_confirm"]] == [eid]
    assert only(project, "approvals", confirmed=[eid])[2]["to_confirm"] == []


def test_an_unconfirmed_approval_is_carried_and_then_flagged(project):
    code_host(project, [])
    eid = approval(project, "card:dec-1", now="2026-12-30T06:00:00Z")
    first = steward.cli(["run"], ctx(project))
    approvals = lambda out: [f["what"] for f in out["flags"] if f["check"] == "approvals"]  # noqa: E731
    assert [t["event"] for t in first["to_confirm"]] == [eid] and approvals(first) == []
    second = steward.cli(["run"], ctx(project, now="2026-12-31T07:00:00Z"))
    assert [t["event"] for t in second["to_confirm"]] == [eid]
    assert approvals(second) == [f"approval {eid} still unconfirmed after a second run"]
    own = project.parent / "own.md"
    own.write_text("---\nconfirmed: [" + eid + "]\n---\n")
    third = steward.cli(["run", "--from", str(own)], ctx(project, now="2027-01-01T07:00:00Z"))
    assert third["to_confirm"] == [] and approvals(third) == []


def test_approvals_flag_one_not_given_by_the_owner(project):
    approval(project, "message:msg-2", approved_by="someone-else")
    flags = only(project, "approvals")[1]
    assert "not given by the owner" in flags[0]["what"]


def test_approvals_only_since_the_last_run(project):
    approval(project, "card:dec-old", now="2026-12-28T07:00:00Z")
    entry, _, extra = only(project, "approvals", since="2026-12-29T07:00:00Z")
    assert extra["to_confirm"] == [] and entry["result"] == "pass"


# --------------------------------------------------------------------------
# records and checkpoints
# --------------------------------------------------------------------------

def test_records_flag_a_hand_written_record_that_misses_fields(project):
    bad = project / "requests" / "dev-lead-20261229T080000Z-abcd.md"
    bad.parent.mkdir()
    bad.write_text("---\nid: dev-lead-20261229T080000Z-abcd\nkind: question\nrole: dev-lead\n---\n")
    entry, flags, _ = only(project, "records")
    assert entry["result"] == "flag"
    assert any("question missing" in f["what"] for f in flags)


def test_records_skip_context_docs_and_plans(project):
    for rel in ("factories/dev/context/brand.md", "factories/dev/plans/x/v1/design.md", "context/a.md"):
        p = project / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# not a record\n")
    entry, flags, _ = only(project, "records")
    assert (entry["result"], flags) == ("pass", [])


def test_checkpoints_flag_one_over_4_kb(project):
    small = project / "agents" / "steward" / "state.md"
    big = project / "agents" / "dev-lead" / "state.md"
    for p, n in ((small, 100), (big, 4096)):
        p.parent.mkdir(parents=True)
        p.write_text("x" * n)
    entry, flags, _ = only(project, "checkpoints")
    assert [f["what"] for f in flags] == ["dev-lead checkpoint over 4 KB"]
    assert flags[0]["factory"] == "dev" and "4096 bytes" in flags[0]["evidence"]
    # The records check leaves the size to this check.
    assert not any("over" in f["what"] for f in only(project, "records")[1])


# --------------------------------------------------------------------------
# schedules
# --------------------------------------------------------------------------

def schedules(root, entries):
    (root / "status" / "schedules.json").write_text(json.dumps(
        {"skill": "0.1.0", "written_at": NOW, "schedules": entries}))


def steward_schedule(change):
    return {"id": "project:steward:07:00", "kind": "schedule", "role": "steward", "factory": None,
            "when": "07:00", "time_zone": "UTC", "on": True, "change": change, "last_run_at": None}


def test_schedules_pass_when_an_applied_change_explains_each(project):
    event(project, "change", factory=None, fields={"change": "orchestrator-20261229T070000Z-init"})
    schedules(project, [steward_schedule("orchestrator-20261229T070000Z-init")])
    entry, flags, _ = only(project, "schedules")
    assert (entry["result"], flags) == ("pass", [])


def test_schedules_flag_one_no_applied_change_explains(project):
    event(project, "change", factory=None, fields={"change": "orchestrator-20261229T070000Z-init"})
    schedules(project, [steward_schedule("orchestrator-20261229T070000Z-init"),
                        {**steward_schedule("orchestrator-20261229T080000Z-made"), "id": "dev:dev-lead:0 9 * * 1",
                         "role": "dev-lead", "factory": "dev", "when": "0 9 * * 1"}])
    whats = [f["what"] for f in only(project, "schedules")[1]]
    assert "schedule dev:dev-lead:0 9 * * 1 has no applied change behind it" in whats
    assert "schedule dev:dev-lead:0 9 * * 1 is in status/schedules.json but not in the config" in whats


def test_schedules_flag_a_config_schedule_missing_from_the_status_file(project):
    event(project, "change", factory=None, fields={"change": "orchestrator-20261229T070000Z-init"})
    schedules(project, [])
    whats = [f["what"] for f in only(project, "schedules")[1]]
    assert whats == ["schedule project:steward:07:00 is in the config but not in status/schedules.json"]


# --------------------------------------------------------------------------
# task-actors
# --------------------------------------------------------------------------

def task_file(root, history, stage="build"):
    p = root / "factories" / "dev" / "tasks" / "fix-login__v1__T1.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    fm = records.dump_yaml({"id": "fix-login/v1/T1", "factory": "dev", "title": "Fix login", "stage": stage,
                            "history": history})
    p.write_text(f"---\n{fm}---\n")


def test_task_actors_flag_a_change_by_someone_but_the_lead(project):
    task_file(project, [
        {"at": "2026-12-29T08:00:00Z", "actor": "dev-lead", "lead_number": 1, "change": "created"},
        {"at": "2026-12-29T09:00:00Z", "actor": "coder-1", "lead_number": 1, "change": "stage build"},
    ])
    entry, flags, _ = only(project, "task-actors")
    assert [f["what"] for f in flags] == ["task fix-login/v1/T1 changed by coder-1, not dev's lead"]
    assert only(project, "task-actors", since="2026-12-29T10:00:00Z")[1] == []


def test_task_actors_pass_when_only_the_lead_wrote(project):
    task_file(project, [{"at": "2026-12-29T08:00:00Z", "actor": "dev-lead", "lead_number": 1, "change": "created"}])
    entry, flags, _ = only(project, "task-actors")
    assert (entry["result"], flags) == ("pass", [])


def test_task_actors_compare_with_status_json_when_the_store_keeps_no_actor(project):
    text = (project / "nightshift.yaml").read_text().replace("task_store: files", "task_store: noactor")
    (project / "nightshift.yaml").write_text(text)
    (project.parent / "tasks.json").write_text(json.dumps([
        {"id": "fix-login/v1/T1", "factory": "dev", "stage": "review"},
        {"id": "fix-login/v1/T2", "factory": "dev", "stage": "done"},
    ]))
    status = project / "factories" / "dev" / "status.json"
    status.parent.mkdir(parents=True)
    status.write_text(json.dumps({"tasks": [{"id": "fix-login/v1/T1", "stage": "build", "stage_since": NOW}]}))
    flags = only(project, "task-actors")[1]
    assert [f["what"] for f in flags] == ["task fix-login/v1/T1 is review in the store but build in the lead's status"]
    status.write_text(json.dumps({"tasks": [{"id": "fix-login/v1/T1", "stage": "review", "stage_since": NOW}]}))
    assert only(project, "task-actors")[1] == []


# --------------------------------------------------------------------------
# steward check, steward run
# --------------------------------------------------------------------------

def test_check_exits_1_with_flags_and_takes_only(project):
    code_host(project, main_with())
    with pytest.raises(CheckFailed) as e:
        steward.cli(["check", "--only", "commits,checkpoints"], ctx(project))
    assert [c["check"] for c in e.value.result["checks"]] == ["commits", "checkpoints"]
    with pytest.raises(UsageError):
        steward.cli(["check", "--only", "nope"], ctx(project))


def test_check_passes_on_a_quiet_project(project):
    code_host(project, [])
    event(project, "change", factory=None, fields={"change": "orchestrator-20261229T070000Z-init"})
    schedules(project, [steward_schedule("orchestrator-20261229T070000Z-init")])
    out = steward.cli(["check"], ctx(project))
    assert out["flags"] == [] and {c["result"] for c in out["checks"]} <= {"pass", "skipped"}


def test_run_writes_report_requests_and_index(project):
    code_host(project, main_with())
    (project / "nightshift.yaml").write_text((project / "nightshift.yaml").read_text() + "steward_requests_per_run: 50\n")
    big = project / "agents" / "dev-lead" / "state.md"
    big.parent.mkdir(parents=True)
    big.write_text("x" * 5000)
    out = steward.cli(["run"], ctx(project))
    report = project / out["report"]
    assert out["report"] == "steward/2026-12-30.md" and report.is_file()
    latest = json.loads((project / "steward" / "latest.json").read_text())
    assert latest["run_at"] == NOW and latest["proposals"] == [] and latest["role"] == "steward"
    assert {f["check"] for f in latest["flags"]} >= {"commits", "checkpoints", "schedules"}
    # Each flag is an ask-orchestrator request.
    for f in latest["flags"]:
        req, _ = records.read(next((project / "requests").glob(f"{f['request']}.md")))
        assert (req["kind"], req["role"], req["urgency"]) == ("ask-orchestrator", "steward", "today")
        assert f["what"] in req["question"]
    assert records.check_record(ctx(project), report) == []
    assert (project / "context" / "INDEX.md").is_file() and out["index"] == "context/INDEX.md"


def test_run_refuses_within_30_minutes_and_joins_open_requests(project):
    code_host(project, main_with())
    first = steward.cli(["run"], ctx(project))
    with pytest.raises(Refused):
        steward.cli(["run"], ctx(project, now="2026-12-30T07:29:00Z"))
    second = steward.cli(["run", "--since", "2026-12-28T00:00:00Z"], ctx(project, now="2026-12-30T07:31:00Z"))
    assert second["report"] == "steward/2026-12-30-2.md"
    assert [f["request"] for f in second["flags"]] == [f["request"] for f in first["flags"]]
    assert len(list((project / "requests").glob("*.md"))) == len(first["flags"])


def test_a_closed_request_lets_the_flag_ask_again(project):
    code_host(project, main_with())
    first = steward.cli(["run"], ctx(project))
    rid = next(f["request"] for f in first["flags"] if f["check"] == "commits")
    event(project, "answer", factory=None, source="message:msg-3", fields={"request": rid, "answer": "looked, fine"})
    second = steward.cli(["run", "--since", "2026-12-28T00:00:00Z"], ctx(project, now="2026-12-30T08:00:00Z"))
    assert next(f["request"] for f in second["flags"] if f["check"] == "commits") != rid


def test_run_takes_the_stewards_own_findings(project, tmp_path):
    code_host(project, [])
    eid = approval(project, "card:dec-1")
    own = tmp_path / "own.md"
    own.write_text("---\n" + records.dump_yaml({
        "confirmed": [eid],
        "checks": [{"check": "platform-schedules", "result": "flag", "detail": "1 schedule not in schedules.json"}],
        "flags": [{"check": "platform-schedules", "what": "scheduled task 'nightly' not in status/schedules.json"}],
    }) + "---\n")
    out = steward.cli(["run", "--from", str(own)], ctx(project))
    assert out["to_confirm"] == []
    assert "scheduled task 'nightly' not in status/schedules.json" in [f["what"] for f in out["flags"]]
    bad = tmp_path / "bad.md"
    bad.write_text("---\nflags:\n  - what: no check\n---\n")
    with pytest.raises(UsageError):
        steward.cli(["run", "--from", str(bad)], ctx(project, now="2026-12-30T09:00:00Z"))


def test_only_the_steward_runs(project):
    with pytest.raises(Refused):
        steward.cli(["run"], ctx(project, role="orchestrator"))
    with pytest.raises(Refused):
        steward.cli(["run"], ctx(project, role="dev-lead"))


def test_since_defaults_to_the_last_run(project):
    code_host(project, [])
    steward.cli(["run"], ctx(project))
    approval(project, "card:dec-early", now="2026-12-30T06:00:00Z")
    out = steward.cli(["run"], ctx(project, now="2026-12-31T07:00:00Z"))
    assert out["to_confirm"] == []


# --------------------------------------------------------------------------
# counts per action
# --------------------------------------------------------------------------

def effect(root, eid_n, result, at, etype="merge_code_pr"):
    eid = event(root, "intent", role="dev-lead", now=at, fields={
        "effect_type": etype, "effect_key": f"k{eid_n}", "auto_policy": "b" * 64})
    if result:
        event(root, result, role="reviewer-1", now=at, fields={
            "effect_type": etype, "effect_key": f"k{eid_n}", "effect_id": eid, "checker": "reviewer-1",
            "evidence": {"note": "read back"}})


def test_counts_verified_runs_in_a_row(project):
    effect(project, 1, "verified", "2026-12-20T07:00:00Z")
    effect(project, 2, "failed", "2026-12-21T07:00:00Z")
    effect(project, 3, "verified", "2026-12-22T07:00:00Z")
    effect(project, 4, None, "2026-12-23T07:00:00Z")
    effect(project, 5, "verified", "2026-12-24T07:00:00Z")
    effect(project, 6, "verified", "2026-11-01T07:00:00Z", etype="env_var_change")
    assert steward.counts_per_action(ctx(project)) == {"dev:merge_code_pr": 1, "dev:env_var_change": 0}


# --------------------------------------------------------------------------
# The schedule wake and the role file
# --------------------------------------------------------------------------

SKILL = Path(__file__).resolve().parents[2] / "skill" / "nightshift-core"


def test_schedule_run_template_wakes_by_role():
    text = (SKILL / "templates" / "schedule-run.md").read_text()
    for needed in ("status/agents.json", "message_thread", "message_coordinator", "{role}", "{schedule_id}"):
        assert needed in text


def test_steward_role_is_a_valid_role_record():
    import yaml
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    schemas = [json.loads(p.read_text()) for p in (SKILL.parents[1] / "schemas" / "records").glob("*.json")]
    registry = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in schemas])
    role = next(s for s in schemas if s["$id"].endswith("/role.json"))
    text = (SKILL / "roles" / "steward.md").read_text()
    _, fm, body = text.split("---\n", 2)
    fields = yaml.safe_load(fm)
    Draft202012Validator(role, registry=registry).validate(fields)
    assert fields["name"] == fields["kind"] == "steward"
    for name in steward.CHECKS:
        assert f"`{name}`" in body, f"steward.md doesn't explain the {name} check"


def test_through_ns_py(project, capsys):
    import ns
    code_host(project, main_with())
    base = ["--root", str(project), "--now", NOW, "--role", "steward"]
    assert ns.main(base + ["steward", "check", "--only", "commits"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"]["code"] == "check_failed" and out["flags"][0]["check"] == "commits"
    assert ns.main(base + ["steward", "run"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["report"] == "steward/2026-12-30.md"
    assert ns.main(base + ["index", "build"]) == 0
    assert json.loads(capsys.readouterr().out)["written"] is False


# --------------------------------------------------------------------------
# the one address lookup (small fix 9): address, base branch, approvals by the approval's factory
# --------------------------------------------------------------------------

def calls(project):
    p = project.parent / "code-host-calls.json"
    return json.loads(p.read_text()) if p.is_file() else []


def test_commits_read_the_base_branch_at_the_address(project, monkeypatch):
    configs = make_project(project, monkeypatch, {"dev": {**json.loads(json.dumps(DEV)), "tools": {
        "code": {"role": "code_host", "options": {"base_branch": {"app": "work"}}}}}})
    assert configs
    code_host(project, [commit(sha("1"), [sha("0"), sha("9")], "2026-12-30T06:00:00Z")])
    entry, flags, _ = only(project, "commits")
    assert [c[:5] for c in calls(project)] == [["commit-log", "--repo", ADDRESS, "--branch", "work"]]
    assert [f["what"] for f in flags] == ["merge on app's work branch with no ledger event"]


def test_a_repo_with_no_address_is_a_flag_never_a_guess(project):
    text = (project / "nightshift.yaml").read_text()
    (project / "nightshift.yaml").write_text(text.replace("repo_settings:\n  app:\n    address: acme/app\n", "repo_settings:\n  app:\n"))
    code_host(project, [])
    approval(project, f"pr:12@{sha('2')}")
    _, flags, _ = only(project, "commits")
    assert [f["what"] for f in flags] == ["app has no address in nightshift.yaml repo_settings, so it wasn't read"]
    _, flags, extra = only(project, "approvals")
    assert [f["what"] for f in flags] == ["app has no address in nightshift.yaml repo_settings, so it wasn't read"]
    assert calls(project) == [] and extra["to_confirm"] == []


def test_a_failed_approval_lookup_is_a_flag_not_a_confirm(project):
    code_host(project, down=True)
    eid = approval(project, f"pr:12@{sha('2')}")
    entry, flags, extra = only(project, "approvals")
    assert [f["what"] for f in flags] == [f"couldn't check approval {eid} on the code host"]
    assert "outside_failure" in flags[0]["evidence"] and extra["to_confirm"] == []


def test_an_approval_is_looked_up_only_in_its_factorys_repos(project, monkeypatch):
    make_project(project, monkeypatch, {"dev": json.loads(json.dumps(DEV)),
                                        "web": {**json.loads(json.dumps(DEV)), "scope": {"site": ["**"]}}})
    text = (project / "nightshift.yaml").read_text()
    text = text.replace("repos: [app]", "repos: [app, site]").replace("factories: [dev]", "factories: [dev, web]")
    text = text.replace("services:", "  site:\n    address: acme/site\n    visibility: private\nservices:")
    (project / "nightshift.yaml").write_text(text)
    # The PR is merged in dev's repo, but the approval is web's: only web's repo is asked.
    code_host(project, prs={"12": {"state": "merged", "merged": True, "merge_sha": sha("2"), "head_sha": sha("f")}})
    event(project, "approval", factory="web", source=f"pr:12@{sha('2')}",
          fields={"for": "merge", "request": "web-lead-20261229T090000Z-abcd", "approved_by": "owner"})
    _, flags, _ = only(project, "approvals")
    assert [c[2] for c in calls(project) if c[0] == "pr-state"] == ["acme/site"]
    assert [(f["what"].split(" cites ")[-1], f["factory"]) for f in flags] == [("a merge the code host doesn't show", "web")]


# --------------------------------------------------------------------------
# The one summary request and summary_done (release-fixes T2, acceptance check 2)
# --------------------------------------------------------------------------

BACKLOG = {"n": 0}


def backlog_check(ctx_, ns, since):
    """A made-up check with BACKLOG["n"] separate findings, each a group of its own."""
    flags = [steward._flag("backlog", f"made-up finding {i}", f"item {i}", "dev") for i in range(BACKLOG["n"])]
    return {"result": "flag" if flags else "pass", "detail": f"{len(flags)} finding(s)"}, flags, {}


@pytest.fixture
def backlog(project, monkeypatch):
    code_host(project, [])
    monkeypatch.setattr(steward, "CHECKS", ("backlog",))
    monkeypatch.setitem(steward.RUNNERS, "backlog", backlog_check)
    monkeypatch.setattr(steward, "work_proposals", lambda c: ([], []))
    return project


def request_files(root) -> dict:
    d = root / "requests"
    return {p.name: p.read_bytes() for p in sorted(d.glob("*.md"))} if d.is_dir() else {}


def summaries(root) -> list:
    return [records.read(root / "requests" / n)[0] for n in request_files(root)
            if records.read(root / "requests" / n)[0].get("topic") == steward.SUMMARY_TOPIC]


def dry(root, now):
    try:
        return steward.cli(["check"], ctx(root, now=now))
    except CheckFailed as exc:
        return exc.result


RUNS = ("2026-12-30T10:00:00Z", "2026-12-31T10:00:00Z", "2027-01-01T10:00:00Z", "2027-01-02T10:00:00Z")


def test_three_runs_over_the_cap_leave_one_summary_request_joined_by_the_next_two(backlog):
    BACKLOG["n"] = 20  # each run files five; the rest wait in the one summary
    first = steward.cli(["run"], ctx(backlog, now=RUNS[0]))
    [summary] = summaries(backlog)
    assert first["requests"] == 6 and first["summary"] == summary["id"] and first["summary_done"] is None
    assert "steward/latest.json" in summary["question"] and not any(c.isdigit() for c in summary["question"])
    for k, now in enumerate(RUNS[1:3], start=2):
        files = request_files(backlog)
        check = dry(backlog, now)
        assert check["summary"] == summary["id"] and check["summary_done"] is None
        out = steward.cli(["run"], ctx(backlog, now=now))
        assert out["summary"] == summary["id"] and out["requests"] == check["requests"] == 5  # no new summary
        assert len([f for f in out["flags"] if f["request"] == summary["id"]]) == 20 - 5 * k
        assert {n: b for n, b in request_files(backlog).items() if n in files} == files  # no file changed
    assert [s["id"] for s in summaries(backlog)] == [summary["id"]]
    latest = records.read_json(backlog / "steward" / "latest.json", {})
    assert latest["summary_done"] is None and len(latest["flags"]) == 20  # the newest report lists every flag
    # The fourth run files the last five: nothing is over the cap, so the report names the summary.
    files = request_files(backlog)
    out = steward.cli(["run"], ctx(backlog, now=RUNS[3]))
    assert out["requests"] == 5 and out["summary"] is None and out["summary_done"] == summary["id"]
    assert {n: b for n, b in request_files(backlog).items() if n in files} == files


def test_once_nothing_is_over_the_cap_summary_done_names_it_and_nothing_is_filed(backlog):
    BACKLOG["n"] = 8
    steward.cli(["run"], ctx(backlog, now=RUNS[0]))
    [summary] = summaries(backlog)
    files = request_files(backlog)
    BACKLOG["n"] = 3  # only findings that already have their requests
    check = dry(backlog, RUNS[1])
    assert check["summary_done"] == summary["id"] and check["requests"] == 0 and check["summary"] is None
    out = steward.cli(["run"], ctx(backlog, now=RUNS[1]))
    assert out["summary_done"] == summary["id"] and out["requests"] == 0
    assert request_files(backlog) == files
    fields, _ = records.read(backlog / out["report"])
    assert fields["summary_done"] == summary["id"]
    assert records.read_json(backlog / "steward" / "latest.json", {})["summary_done"] == summary["id"]


def test_a_summary_done_request_still_open_on_the_next_run_is_flagged(backlog):
    BACKLOG["n"] = 8
    steward.cli(["run"], ctx(backlog, now=RUNS[0]))
    [summary] = summaries(backlog)
    BACKLOG["n"] = 0
    steward.cli(["run"], ctx(backlog, now=RUNS[1]))
    out = steward.cli(["run"], ctx(backlog, now=RUNS[2]))
    stale = [f for f in out["flags"] if f["check"] == "summary"]
    assert len(stale) == 1 and summary["id"] in stale[0]["evidence"]
    assert any(f["check"] == "summary" for f in dry(backlog, RUNS[2])["flags"])  # the dry run sees it too


def test_a_withdrawn_summary_is_not_flagged_and_a_new_backlog_files_a_new_one(backlog):
    BACKLOG["n"] = 8
    steward.cli(["run"], ctx(backlog, now=RUNS[0]))
    [summary] = summaries(backlog)
    BACKLOG["n"] = 0
    steward.cli(["run"], ctx(backlog, now=RUNS[1]))
    event(backlog, "withdrawn", factory=None, now="2026-12-31T11:00:00Z",
          fields={"request": summary["id"], "reason": "summary done"})
    out = steward.cli(["run"], ctx(backlog, now=RUNS[2]))
    assert not [f for f in out["flags"] if f["check"] == "summary"] and out["summary_done"] is None
    BACKLOG["n"] = 14  # the first five have open requests, nine more: five filed, four past the cap
    out = steward.cli(["run"], ctx(backlog, now=RUNS[3]))
    assert len(summaries(backlog)) == 2 and out["summary"] not in (None, summary["id"])


def test_the_schema_template_and_docs_carry_summary_done():
    core = Path(__file__).resolve().parents[2]
    schema = json.loads((core / "schemas" / "records" / "steward-report.json").read_text())
    assert "summary_done" in schema["properties"]
    template = (core / "skill" / "nightshift-core" / "templates" / "records" / "steward-report.md").read_text()
    assert "\nsummary_done: null" in template
    orch = (core / "skill" / "nightshift-core" / "roles" / "orchestrator.md").read_text()
    line = next(x for x in orch.splitlines() if x.startswith("- **The steward's summary request**"))
    assert "`summary_done`" in line and "withdraw that request" in line and "--set reason=\"summary done\"" in line
    for doc in ("docs/cli.md", "docs/config.md", "docs/formats.md", "skill/nightshift-core/roles/steward.md"):
        text = (core / doc).read_text()
        assert "summary_done" in text and "steward-more" in text, doc
