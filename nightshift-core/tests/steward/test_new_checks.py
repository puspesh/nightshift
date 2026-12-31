"""The four steward-full checks (plan steward-full, acceptance check 3).

stale-docs, handovers, tool-grants and plans-store: each flags its case and
stays quiet otherwise. The project is the made-up one in steward_support.py;
the code host is a fake that answers in the test, never over a network.
"""
import json
import os
import pytest

from steward_support import ADDRESS, DEV, POLICY, code_host, ctx, event, make_project, sha

from nslib import NotEnabled, records, steward

NEW = ("stale-docs", "handovers", "tool-grants", "plans-store")


def only(root, name, **kw):
    checks, flags, extra = steward.run_checks(ctx(root), [name], **kw)
    assert [c["check"] for c in checks] == [name]
    return checks[0], flags


def write(path, fields, body=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{records.dump_yaml(fields)}---\n{body}")
    return path


def doc(root, name="env", folder="factories/dev/context", **fields):
    base = {"owner": "dev-lead", "kind": "reference", "read_by": ["dev-*"]}
    return write(root / folder / f"{name}.md", {**base, **fields}, "# Env\n")


def touch(path, iso):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("x\n")
    t = records.parse_time(iso).timestamp()
    os.utime(path, (t, t))


class FakeCodeHost:
    """Stands in for steward.adapter: answers commits_by_path from a list, records each call."""

    def __init__(self, commits=(), has=True):
        self.commits, self.has, self.calls = list(commits), has, []

    def __call__(self, ctx_, role, factory):
        assert role == "code_host"

        def call(argv):
            self.calls.append(list(argv))
            if not self.has:
                raise NotEnabled("code_host adapter fake has no commits_by_path operation")
            assert argv[0] == "commits-by-path"
            return {"commits": self.commits, "truncated": False}

        return {"operations": ["commits_by_path"]}, call


def test_the_four_checks_are_core_checks():
    assert set(NEW) <= set(steward.CHECKS) and set(NEW) <= set(steward.RUNNERS)


# --------------------------------------------------------------------------
# stale-docs
# --------------------------------------------------------------------------

def test_stale_docs_flags_a_repo_path_changed_since_the_commit(project, monkeypatch):
    fake = FakeCodeHost([{"sha": sha("9"), "time": "2026-12-29T12:00:00Z", "paths": ["docs/env.md"]}])
    monkeypatch.setattr(steward, "adapter", fake)
    doc(project, watch=["app:docs/env.md"], verified_against=f"{sha('3')[:7]} (2026-12-28)")
    entry, flags = only(project, "stale-docs")
    assert entry["result"] == "flag" and len(flags) == 1
    f = flags[0]
    assert f["factory"] == "dev" and "factories/dev/context/env.md is stale" in f["what"]
    assert "dev-lead writes a lesson" in f["what"] and sha("9") in f["evidence"]
    # Asked at the repo's address, since the commit, for the watched path only.
    assert fake.calls == [["commits-by-path", "--repo", ADDRESS, "--since", sha("3")[:7], "--path", "docs/env.md"]]


def test_stale_docs_is_quiet_when_nothing_changed(project, monkeypatch):
    monkeypatch.setattr(steward, "adapter", FakeCodeHost([]))
    doc(project, watch=["app:docs/env.md"], verified_against=f"{sha('3')[:7]} (2026-12-28)")
    entry, flags = only(project, "stale-docs")
    assert (entry["result"], flags) == ("pass", [])
    assert entry["detail"] == "1 watched context doc(s) checked"


def test_stale_docs_reads_a_plain_path_in_the_docs_own_repo_and_a_date_as_since(project, monkeypatch):
    fake = FakeCodeHost([])
    monkeypatch.setattr(steward, "adapter", fake)
    doc(project, folder="context", where="app:docs/env.md", watch=["docs/env.md", "deploy/*.yaml"],
        verified_against="2026-12-28")
    assert only(project, "stale-docs")[1] == []
    # A date alone counts to the end of that day in UTC.
    assert fake.calls == [["commits-by-path", "--repo", ADDRESS, "--since", "2026-12-29T00:00:00Z",
                           "--path", "docs/env.md", "--path", "deploy/*.yaml"]]


def test_stale_docs_flags_a_code_host_without_commits_by_path_never_silence(project):
    # The real seam with the fake code host from fake_adapters/, whose manifest lacks the operation.
    doc(project, watch=["app:docs/env.md"], verified_against=sha("3")[:7])
    entry, flags = only(project, "stale-docs")
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == [
        "context doc factories/dev/context/env.md can't run: code host has no commits_by_path (owner dev-lead)"]


def test_stale_docs_flags_a_repo_with_no_address(project, monkeypatch):
    monkeypatch.setattr(steward, "adapter", FakeCodeHost([]))
    text = (project / "nightshift.yaml").read_text().replace("    address: acme/app\n", "")
    (project / "nightshift.yaml").write_text(text)
    doc(project, watch=["app:docs/env.md"], verified_against=sha("3")[:7])
    flags = only(project, "stale-docs")[1]
    assert [f["what"] for f in flags] == ["app has no address in nightshift.yaml repo_settings, so it wasn't read"]


def test_stale_docs_compares_project_files_by_time(project, monkeypatch):
    monkeypatch.setattr(steward, "adapter", lambda *a: pytest.fail("project files never go to the code host"))
    doc(project, folder="context", watch=["factories/dev/factory.yaml"], verified_against="2026-12-28")
    target = project / "factories" / "dev" / "factory.yaml"
    touch(target, "2026-12-28T22:00:00Z")  # the same day: inside the check
    assert only(project, "stale-docs")[1] == []
    touch(target, "2026-12-29T09:30:00Z")
    flags = only(project, "stale-docs")[1]
    assert len(flags) == 1 and flags[0]["evidence"] == "factories/dev/factory.yaml changed 2026-12-29T09:30:00Z"
    assert "factory" not in flags[0]  # a project-wide doc


def test_stale_docs_watches_a_ledger_event_kind(project):
    doc(project, folder="context", watch=["event:change"], verified_against="2026-12-29T08:00:00Z")
    event(project, "change", fields={"change": "orchestrator-20261229T070000Z-a"}, now="2026-12-29T07:00:00Z")
    assert only(project, "stale-docs")[1] == []
    eid = event(project, "change", fields={"change": "orchestrator-20261229T090000Z-b"}, now="2026-12-29T09:00:00Z")
    flags = only(project, "stale-docs")[1]
    assert len(flags) == 1 and flags[0]["evidence"] == f"ledger event {eid} (change)"


def test_stale_docs_flags_a_watched_doc_with_no_verified_against(project):
    doc(project, folder="context", watch=["factories/dev/factory.yaml"])
    flags = only(project, "stale-docs")[1]
    assert len(flags) == 1 and "has no verified_against" in flags[0]["what"]


def test_stale_docs_ignores_a_doc_that_watches_nothing(project):
    doc(project, verified_against="2026-12-01")
    entry, flags = only(project, "stale-docs")
    assert (entry["result"], flags, entry["detail"]) == ("pass", [], "0 watched context doc(s) checked")


# --------------------------------------------------------------------------
# handovers
# --------------------------------------------------------------------------

def hand_off(root, iid, received):
    return write(root / "factories" / "dev" / "intake" / f"{iid}.md", {
        "id": iid, "kind": "hand-off", "role": "orchestrator", "factory": "dev", "received_at": received,
        "from_factory": "site", "from_task": "launch/v1/T2", "trust": "trusted"})


def status(root, **fields):
    p = root / "factories" / "dev" / "status.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(fields))


def test_handovers_flags_a_hand_off_no_lead_took_within_the_queue_limit(project):
    hand_off(project, "orchestrator-20261230T030000Z-a1b2", "2026-12-30T03:00:00Z")  # 4 h ago, limit 2 h
    hand_off(project, "orchestrator-20261230T060000Z-c3d4", "2026-12-30T06:00:00Z")  # 1 h ago: still in time
    entry, flags = only(project, "handovers")
    assert entry["result"] == "flag" and entry["detail"] == "2 hand-off(s) checked"
    assert [f["what"] for f in flags] == [
        "hand-off orchestrator-20261230T030000Z-a1b2 (from site task launch/v1/T2) not taken by dev's lead "
        "within its queue limit"]
    assert "limit 7200s" in flags[0]["evidence"]


def test_handovers_is_quiet_once_a_lead_took_it_in_time(project):
    iid = "orchestrator-20261230T030000Z-a1b2"
    hand_off(project, iid, "2026-12-30T03:00:00Z")
    status(project, taken=[{"intake": iid, "decision": "taken", "at": "2026-12-30T04:00:00Z"}])
    assert only(project, "handovers") == ({"check": "handovers", "result": "pass",
                                           "detail": "1 hand-off(s) checked"}, [])


def test_handovers_flags_one_taken_late_once(project):
    iid = "orchestrator-20261230T000000Z-a1b2"
    hand_off(project, iid, "2026-12-30T00:00:00Z")
    status(project, taken=[{"intake": iid, "decision": "rejected", "at": "2026-12-30T05:00:00Z"}])
    flags = only(project, "handovers")[1]
    assert [f["what"] for f in flags] == [
        f"hand-off {iid} (from site task launch/v1/T2) was rejected by dev's lead after its queue limit"]
    assert only(project, "handovers", since="2026-12-30T06:00:00Z")[1] == []  # reported on an earlier run


def test_handovers_follow_the_factorys_own_queue_limit(ns_root, monkeypatch):
    cfg = json.loads(json.dumps(DEV))
    cfg["stage_wait_limits"] = {"queue": "6h"}
    make_project(ns_root, monkeypatch, {"dev": cfg})
    hand_off(ns_root, "orchestrator-20261230T030000Z-a1b2", "2026-12-30T03:00:00Z")
    assert only(ns_root, "handovers")[1] == []


def test_handovers_ignore_other_intake_kinds(project):
    write(project / "factories" / "dev" / "intake" / "orchestrator-20261229T000000Z-e5f6.md", {
        "id": "orchestrator-20261229T000000Z-e5f6", "kind": "request", "received_at": "2026-12-29T00:00:00Z"})
    assert only(project, "handovers") == ({"check": "handovers", "result": "pass",
                                           "detail": "0 hand-off(s) checked"}, [])


# --------------------------------------------------------------------------
# tool-grants
# --------------------------------------------------------------------------

RUN = "dev-lead-20261230T050000Z-ab12"


def granted_project(root, monkeypatch, lead_tools=("code",), coder_tools=()):
    cfg = json.loads(json.dumps(DEV))
    cfg["tools"]["second"] = {"role": "other_model", "adapter": "somemodel"}
    cfg["agents"]["dev-lead"]["tools"] = list(lead_tools)
    cfg["agents"]["coder"]["tools"] = list(coder_tools)
    cfg["effects"] = {"merge_code_pr": {"through": {"role": "code_host"}},
                      "env_var_change": {"through": None}}
    make_project(root, monkeypatch, {"dev": cfg})


def run_record(root, **fields):
    base = {"id": RUN, "role": "dev-lead", "factory": "dev", "policy_hash": POLICY,
            "trigger": {"kind": "request", "at": "2026-12-30T05:00:00Z"}, "timeline": [], "decisions": [],
            "ledger_events": [], "lessons": [], "result": None}
    return write(root / "factories" / "dev" / "runs" / "2026-12" / f"{RUN}.md", {**base, **fields})


def model_call(tool="second"):
    return {"at": "2026-12-30T05:30:00Z", "tool": tool, "adapter": "somemodel", "sent": "Is this clear?",
            "result": "Yes.", "effect": "dev-lead-20261230T053000Z-cd34"}


def test_tool_grants_flags_a_model_call_without_a_grant(ns_root, monkeypatch):
    granted_project(ns_root, monkeypatch, lead_tools=["code"])
    run_record(ns_root, other_model_calls=[model_call()])
    entry, flags = only(ns_root, "tool-grants")
    assert entry["result"] == "flag" and entry["detail"] == "1 run record(s) checked"
    assert [f["what"] for f in flags] == [
        f"run {RUN} used tool second without a grant: tool 'second' is not granted to dev-lead"]
    assert flags[0]["evidence"].startswith(f"factories/dev/runs/2026-12/{RUN}.md: other_model_calls")


def test_tool_grants_is_quiet_for_a_granted_call_and_an_old_one(ns_root, monkeypatch):
    granted_project(ns_root, monkeypatch, lead_tools=["code", "second"])
    run_record(ns_root, other_model_calls=[model_call()])
    assert only(ns_root, "tool-grants") == ({"check": "tool-grants", "result": "pass",
                                             "detail": "1 run record(s) checked"}, [])
    granted_project(ns_root, monkeypatch, lead_tools=["code"])
    assert only(ns_root, "tool-grants", since="2026-12-30T06:00:00Z")[1] == []  # before the last run


def test_tool_grants_reads_tool_names_in_the_timeline(ns_root, monkeypatch):
    granted_project(ns_root, monkeypatch, lead_tools=["code", "relay:alerts"])
    run_record(ns_root, timeline=[
        {"at": "2026-12-30T05:10:00Z", "note": "opened the PR with tool:code"},
        {"at": "2026-12-30T05:20:00Z", "note": "posted through tool:relay"},
        {"at": "2026-12-30T05:40:00Z", "note": "asked tool:second for a second opinion"},
    ])
    flags = only(ns_root, "tool-grants")[1]
    assert [f["what"] for f in flags] == [f"run {RUN} names tool second, which dev-lead isn't granted"]
    assert flags[0]["evidence"] == f"factories/dev/runs/2026-12/{RUN}.md: timeline at 2026-12-30T05:40:00Z"


def intent(root, role, effect_type, now="2026-12-30T05:45:00Z"):
    return event(root, "intent", role=role, source="pr:7@" + sha("7"), now=now, fields={
        "effect_type": effect_type, "effect_key": "pr=7", "effect_id": "pending", "approval": "x"})


def test_tool_grants_flags_an_effect_done_without_a_tool_for_its_role(ns_root, monkeypatch):
    granted_project(ns_root, monkeypatch, lead_tools=["second"], coder_tools=["code"])
    by_lead = intent(ns_root, "dev-lead", "merge_code_pr")
    by_coder = intent(ns_root, "coder-2", "merge_code_pr")  # a numbered role reads its base entry
    by_hand = intent(ns_root, "dev-lead", "env_var_change")  # done by hand: no tool to grant
    run_record(ns_root, ledger_events=[by_lead, by_coder, by_hand])
    flags = only(ns_root, "tool-grants")[1]
    assert [f["what"] for f in flags] == [
        f"dev-lead did merge_code_pr in run {RUN} with no granted tool for the code_host role"]
    assert flags[0]["evidence"] == f"factories/dev/runs/2026-12/{RUN}.md: ledger event {by_lead}"


def test_tool_grants_says_when_the_rules_changed_after_the_run_started(ns_root, monkeypatch):
    granted_project(ns_root, monkeypatch, lead_tools=["code"])
    event(ns_root, "change", fields={"change": "orchestrator-20261230T060000Z-tools"}, now="2026-12-30T06:00:00Z")
    run_record(ns_root, other_model_calls=[model_call()])
    flags = only(ns_root, "tool-grants")[1]
    assert flags[0]["evidence"].endswith("; rules changed since the run started "
                                         "(orchestrator-20261230T060000Z-tools), checked against the rules in force now")


# --------------------------------------------------------------------------
# plans-store
# --------------------------------------------------------------------------

TABLE = """# Work plan

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Fix the login form | build | app:src/login/** | | form test passes | S |
| T2 | Review the fix | review | | T1 | review passes | S |
"""


def frozen_plan(root, slug="fix-login", version=1):
    p = root / "factories" / "dev" / "plans" / slug / f"v{version}" / "work-plan.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(TABLE)


def task(root, tid, stage="build"):
    write(root / "factories" / "dev" / "tasks" / (tid.replace("/", "__") + ".md"),
          {"id": tid, "factory": "dev", "title": "A task", "stage": stage, "history": []})


def test_plans_store_flags_a_plan_task_missing_from_the_store(project):
    frozen_plan(project)
    status(project, plans=[{"slug": "fix-login", "version": 1, "status": "running"}])
    task(project, "fix-login/v1/T1")
    entry, flags = only(project, "plans-store")
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == ["task fix-login/v1/T2 of plan fix-login/v1 is missing from dev's task store"]
    assert flags[0]["evidence"] == "factories/dev/plans/fix-login/v1/work-plan.md row T2"


def test_plans_store_flags_a_store_task_no_plan_explains(project):
    task(project, "side-job/v1/T1")
    flags = only(project, "plans-store")[1]
    assert [f["what"] for f in flags] == ["task side-job/v1/T1 in dev's task store has no plan or intake item behind it"]


def test_plans_store_is_quiet_when_plan_and_store_agree(project):
    frozen_plan(project)
    status(project, plans=[{"slug": "fix-login", "version": 1, "status": "done"}])
    task(project, "fix-login/v1/T1", "done")
    task(project, "fix-login/v1/T2", "done")
    assert only(project, "plans-store") == ({"check": "plans-store", "result": "pass",
                                             "detail": "4 task(s) compared"}, [])


def test_plans_store_takes_a_plan_a_run_record_names(project):
    # A run started by an intake item names the plan it made: that explains the plan's tasks.
    write(project / "factories" / "dev" / "runs" / "2026-12" / f"{RUN}.md", {
        "id": RUN, "plan": "from-intake/v2", "trigger": {"kind": "request", "intake": "orchestrator-x",
                                                        "at": "2026-12-30T05:00:00Z"}})
    task(project, "from-intake/v2/T1")
    assert only(project, "plans-store")[1] == []


def test_plans_store_does_not_count_a_plan_not_yet_started(project):
    frozen_plan(project)
    status(project, plans=[{"slug": "fix-login", "version": 1, "status": "approved"}])
    assert only(project, "plans-store")[1] == []


def test_plans_store_notes_a_plan_whose_table_is_not_in_project_files(project):
    status(project, plans=[{"slug": "repo-plan", "version": 1, "status": "running"}])
    task(project, "repo-plan/v1/T1")
    entry, flags = only(project, "plans-store")
    assert flags == [] and "plan repo-plan/v1's table isn't in project files" in entry["detail"]


# --------------------------------------------------------------------------
# steward run: each flag becomes an ask-orchestrator request
# --------------------------------------------------------------------------

def test_run_turns_each_new_check_flag_into_a_request(project, monkeypatch):
    code_host(project, [])  # the commits check reads the fake host's empty log
    (project / "nightshift.yaml").write_text((project / "nightshift.yaml").read_text() + "steward_requests_per_run: 50\n")
    real = steward.adapter

    def routed(c, role, factory):
        man, call = real(c, role, factory)
        commits = [{"sha": sha("9"), "time": "2026-12-29T12:00:00Z", "paths": ["docs/env.md"]}]
        return man, lambda argv: {"commits": commits} if argv[0] == "commits-by-path" else call(argv)

    monkeypatch.setattr(steward, "adapter", routed)
    doc(project, watch=["app:docs/env.md"], verified_against=sha("3")[:7])
    hand_off(project, "orchestrator-20261230T030000Z-a1b2", "2026-12-30T03:00:00Z")
    task(project, "side-job/v1/T1")
    out = steward.cli(["run", "--since", "2026-12-30T00:00:00Z"], ctx(project))
    mine = [f for f in out["flags"] if f["check"] in NEW]
    assert {f["check"] for f in mine} == {"stale-docs", "handovers", "plans-store"}
    for f in mine:
        req, _ = records.read(project / "requests" / f"{f['request']}.md")
        assert (req["kind"], req["role"]) == ("ask-orchestrator", "steward") and f["what"] in req["question"]
