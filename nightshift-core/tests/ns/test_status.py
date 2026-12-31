"""status rebuild | write, and agents set | raise-lead | end | remove."""

import json

import pytest

from nslib import ledger
from nslib.records import join_front_matter, make_ctx, read

from ns_helpers import NOW, agent, request_body, write_agents


def make_request(run, write_file, now=NOW, **over):
    path = write_file("req.md", join_front_matter(request_body(**over)))
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", path, now=now)
    assert code == 0, out
    return out["id"]


def waiting(ns_root):
    return json.loads((ns_root / "status/waiting.json").read_text())


def test_waiting_rebuilt_from_requests_and_ledger(run, ns_root, write_file):
    approve = make_request(run, write_file)
    question = make_request(run, write_file, kind="question", question="Blue or green?", short="Pick a colour",
                            blocks=[])
    answered = make_request(run, write_file, kind="question", question="Ship today?", short="Ship today")
    unasked = make_request(run, write_file, short="Not asked yet")
    for rid in (approve, question, answered):
        code, out = run("--role", "orchestrator", "number", "give", "R", "--for", rid, "--hash", "b" * 64,
                        now="2026-12-30T10:05:00Z")
        assert code == 0, out
    code, out = run("--role", "orchestrator", "ledger", "append", "answer", "--source", "message:m1",
                    "--set", f"request={answered}", "--set", "answer=yes")
    assert code == 0, out

    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting")
    assert code == 0, out
    assert out["written"] == ["status/waiting.json"]
    w = waiting(ns_root)
    assert [i["request"] for i in w["items"]] == [approve, question]
    item = w["items"][0]
    assert item == {"number": "R-1", "request": approve, "kind": "approval", "for": "effect",
                    "factory": "development", "short": "Approve env var for flags",
                    "since": "2026-12-30T10:05:00Z", "unblocks": ["pricing-toggle/v2/T4"],
                    "expires_at": "2027-01-06T10:02:11Z"}
    assert unasked not in json.dumps(w)
    assert w["skill"] and w["written_at"] == NOW

    # rebuilt again with nothing new: the file is left alone
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting", now="2026-12-30T12:00:00Z")
    assert out["unchanged"] == ["status/waiting.json"] and waiting(ns_root)["written_at"] == NOW


def test_waiting_survives_losing_the_file(run, ns_root, write_file):
    rid = make_request(run, write_file)
    run("--role", "orchestrator", "number", "give", "R", "--for", rid, "--hash", "b" * 64)
    run("--role", "orchestrator", "status", "rebuild", "--only", "waiting")
    before = waiting(ns_root)
    (ns_root / "status/waiting.json").unlink()
    run("--role", "orchestrator", "status", "rebuild", "--only", "waiting")
    assert waiting(ns_root)["items"] == before["items"]


def test_plan_prs_and_pending_checks(run, ns_root, write_file):
    plan = make_request(run, write_file, short="Merge plan", **{"for": "plan"},
                        evidence=["pr:7", "https://code.example.org/acme/site/pull/7"])
    ctx = make_ctx(ns_root, role="checker-1")
    common = {"effect_type": "merge_code_pr", "effect_key": "pr-3", "checker": "checker-1",
              "evidence": {"url": "https://example.org"}, "policy_hash": "e" * 64}
    ledger.append(ctx, "pending-check", factory="development", source="url:https://example.org", hash="d" * 64,
                  fields={**common, "effect_id": "dev-lead-20261230T090000Z-eff1",
                          "next_check_at": "2026-12-30T12:00:00Z"})
    ledger.append(make_ctx(ns_root, role="checker-1", now=ctx.now.replace(minute=30)), "pending-check",
                  factory="development", source="url:https://example.org", hash="d" * 64,
                  fields={**common, "effect_id": "dev-lead-20261230T090000Z-eff2",
                          "next_check_at": "2026-12-30T12:00:00Z"})
    ledger.append(make_ctx(ns_root, role="checker-1", now=ctx.now.replace(minute=59)), "verified",
                  factory="development", source="url:https://example.org", hash="d" * 64,
                  fields={**common, "effect_id": "dev-lead-20261230T090000Z-eff2"})
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting")
    assert code == 0, out
    w = waiting(ns_root)
    assert w["plan_prs"] == [{"factory": "development", "pr": 7,
                              "url": "https://code.example.org/acme/site/pull/7",
                              "since": NOW, "request": plan}]
    assert [p["effect_id"] for p in w["pending_checks"]] == ["dev-lead-20261230T090000Z-eff1"]


def test_queued_by_asks_per_day(run, ns_root, write_file, effective_stub):
    effective_stub["development"] = {"asks_per_day": 1, "approvals_waiting_max": 5}
    (ns_root / "nightshift.yaml").write_text("time_zone: UTC\nfactories: [development]\n")
    first = make_request(run, write_file)
    second = make_request(run, write_file, short="Second")
    run("--role", "orchestrator", "number", "give", "R", "--for", first, "--hash", "b" * 64)
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting")
    assert waiting(ns_root)["queued"] == [{"request": second, "factory": "development",
                                           "cap": "asks_per_day", "since": NOW}]
    # the next day the cap is free again
    run("--role", "orchestrator", "status", "rebuild", "--only", "waiting", now="2026-12-31T10:00:00Z")
    assert waiting(ns_root)["queued"] == []


def test_only_orchestrator_rebuilds(run):
    code, out = run("--role", "dev-lead", "status", "rebuild")
    assert code == 3
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "nosuch")
    assert code == 2


def test_schedules_and_tools_from_config(run, ns_root, effective_stub):
    (ns_root / "nightshift.yaml").write_text(
        "time_zone: Asia/Singapore\nsteward: \"07:00\"\nfactories: [development]\n"
        "services:\n  code_host: example-host\n  task_store: files\n  uptime: null\n")
    effective_stub["development"] = {
        "agents": {"dev-lead": {"kind": "lead"}, "coder": {"kind": "worker"}},
        "triggers": [{"kind": "request"}, {"kind": "schedule", "cron": "CRON_TZ=Asia/Singapore 0 9 * * 1"},
                     {"kind": "schedule", "cron": "CRON_TZ=UTC 0 3 * * *", "enabled": False}],
        "tools": {"code": {"role": "code_host"}, "docs": {"connector": "drive"}},
    }
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "schedules,tools")
    assert code == 1  # no applied change explains the schedules yet
    assert {f["what"] for f in out["findings"]} == {"project:steward:07:00", "development:dev-lead:0 9 * * 1",
                                                     "development:dev-lead:0 3 * * *"}
    ctx = make_ctx(ns_root, role="orchestrator")
    ledger.append(ctx, "change", factory=None, source="file:changes/x.md", hash="c" * 64,
                  fields={"change": "orchestrator-20261230T090000Z-init", "policy_hash": "a" * 64})
    ledger.append(ctx, "change", factory="development", source="file:changes/y.md", hash="c" * 64,
                  fields={"change": "orchestrator-20261230T091000Z-newf", "policy_hash": "a" * 64})
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "schedules,tools")
    assert code == 0, out
    # a later change doesn't rewrite which change created an existing schedule
    ledger.append(ctx, "change", factory="development", source="file:changes/z.md", hash="c" * 64,
                  fields={"change": "orchestrator-20261230T093000Z-late", "policy_hash": "a" * 64})
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "schedules")
    assert out["unchanged"] == ["status/schedules.json"]
    sched = json.loads((ns_root / "status/schedules.json").read_text())["schedules"]
    assert {s["change"] for s in sched[1:]} == {"orchestrator-20261230T091000Z-newf"}
    assert sched[0] == {"id": "project:steward:07:00", "kind": "schedule", "role": "steward", "factory": None,
                        "when": "07:00", "time_zone": "Asia/Singapore", "on": True,
                        "change": "orchestrator-20261230T090000Z-init", "last_run_at": None}
    assert [(s["role"], s["when"], s["time_zone"], s["on"]) for s in sched[1:]] == [
        ("dev-lead", "0 9 * * 1", "Asia/Singapore", True), ("dev-lead", "0 3 * * *", "UTC", False)]
    tools = json.loads((ns_root / "status/tools.json").read_text())["tools"]
    assert [(t["name"], t.get("role")) for t in tools] == [
        ("code_host", "code_host"), ("connector:drive", None), ("task_store", "task_store")]
    assert tools[0]["last_success_at"] is None


@pytest.mark.parametrize("removed", [None, "orchestrator-20261230T100000Z-remove"])
def test_steward_schedules_for_report_and_review(run, ns_root, monkeypatch, removed):
    """The steward's daily run, daily report and weekly review are three schedules, all off after a remove."""
    from nslib import apply
    monkeypatch.setattr(apply, "removed", lambda root: removed)
    (ns_root / "nightshift.yaml").write_text(
        "time_zone: UTC\nsteward: \"07:00\"\ndaily_report: \"07:30\"\nweekly_review: \"Mon 08:00\"\n"
        "factories: []\n")
    ledger.append(make_ctx(ns_root, role="orchestrator"), "change", factory=None, source="file:changes/x.md",
                  hash="c" * 64, fields={"change": "orchestrator-20261230T090000Z-init", "policy_hash": "a" * 64})
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "schedules")
    assert code == 0, out
    sched = json.loads((ns_root / "status/schedules.json").read_text())["schedules"]
    assert [(s["id"], s["role"], s["factory"], s["when"], s["on"]) for s in sched] == [
        ("project:steward:07:00", "steward", None, "07:00", removed is None),
        ("project:steward:07:30", "steward", None, "07:30", removed is None),
        ("project:steward:Mon 08:00", "steward", None, "Mon 08:00", removed is None)]


def test_no_report_schedules_when_unset(run, ns_root):
    (ns_root / "nightshift.yaml").write_text("time_zone: UTC\nsteward: \"07:00\"\nfactories: []\n")
    ledger.append(make_ctx(ns_root, role="orchestrator"), "change", factory=None, source="file:changes/x.md",
                  hash="c" * 64, fields={"change": "orchestrator-20261230T090000Z-init", "policy_hash": "a" * 64})
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "schedules")
    assert code == 0, out
    sched = json.loads((ns_root / "status/schedules.json").read_text())["schedules"]
    assert [s["id"] for s in sched] == ["project:steward:07:00"]


def test_parts_needing_config_skip_with_a_note(run, ns_root, monkeypatch):
    import sys
    import nslib
    monkeypatch.setitem(sys.modules, "nslib.effective", None)
    monkeypatch.delattr(nslib, "effective", raising=False)
    (ns_root / "nightshift.yaml").write_text("time_zone: UTC\nfactories: [development]\n")
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "tools")
    assert code == 0 and "not built yet" in out["notes"][0]


def test_agents_set_raise_remove(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "dev-lead", "--thread", "cmsg_01Lead",
                    "--model", "opus", "--factory", "development", "--kind", "lead")
    assert code == 0 and out == {"ok": True, "command": "agents set", "role": "dev-lead",
                                 "thread": "cmsg_01Lead", "lead_number": 1}
    code, out = run("--role", "orchestrator", "agents", "set", "coder-1", "--thread", "cmsg_01Coder",
                    "--model", "opus", "--factory", "development", "--kind", "worker")
    assert out["lead_number"] is None
    code, out = run("--role", "orchestrator", "agents", "set", "steward", "--thread", "cmsg_01Stew", "--model", "sonnet")
    assert out["lead_number"] == 1
    code, out = run("--role", "orchestrator", "agents", "set", "helper", "--thread", "cmsg_01H", "--model", "x")
    assert code == 2  # no kind given and none from the name
    code, out = run("--role", "orchestrator", "agents", "raise-lead", "dev-lead", "--from", "2")
    assert code == 3
    code, out = run("--role", "orchestrator", "agents", "raise-lead", "dev-lead", "--from", "1")
    assert out["lead_number"] == 2
    # a replacement thread keeps the raised number
    code, out = run("--role", "orchestrator", "agents", "set", "dev-lead", "--thread", "cmsg_01Lead2", "--model", "opus")
    assert out["lead_number"] == 2
    code, out = run("--role", "orchestrator", "agents", "raise-lead", "coder-1", "--from", "1")
    assert code == 2
    code, out = run("--role", "orchestrator", "agents", "remove", "coder-1")
    assert code == 0
    code, out = run("--role", "orchestrator", "agents", "remove", "coder-1")
    assert code == 4
    code, out = run("--role", "dev-lead", "agents", "remove", "steward")
    assert code == 3
    data = json.loads((ns_root / "status/agents.json").read_text())
    assert [a["role"] for a in data["agents"]] == ["dev-lead", "steward"]
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "agents")
    assert code == 0, out


def test_agents_check_findings(run, ns_root):
    write_agents(ns_root, [agent("dev-lead", "lead", "development"), {"role": "x"}])
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "agents")
    assert code == 1
    problems = {(f["what"], f["problem"]) for f in out["findings"]}
    assert ("dev-lead", "long-running role without a lead number") in problems
    assert ("x", "missing kind") in problems


STATUS = {"state": "running", "reason": "building T3", "current_task": "pricing-toggle/v2/T3", "taken": [],
          "plans": [], "tasks": [], "last_runs": [], "goals": [], "pending_checks": [], "open_requests": []}


def test_lead_writes_its_status(run, ns_root, write_file):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 2), agent("web-lead", "lead", "website", 1)])
    path = write_file("status.json", json.dumps(STATUS))
    code, out = run("--role", "dev-lead", "status", "write", "--factory", "development", "--lead-number", "2",
                    "--from", path)
    assert code == 0, out
    assert out == {"ok": True, "command": "status write", "path": "factories/development/status.json", "written": True}
    data = json.loads((ns_root / out["path"]).read_text())
    assert data["lead_number"] == 2 and data["factory"] == "development" and data["written_at"] == NOW
    code, out = run("--role", "dev-lead", "status", "write", "--factory", "development", "--lead-number", "2",
                    "--from", path, now="2026-12-30T11:00:00Z")
    assert out["written"] is False
    code, out = run("--role", "dev-lead", "status", "write", "--factory", "development", "--lead-number", "1",
                    "--from", path)
    assert code == 3
    code, out = run("--role", "web-lead", "status", "write", "--factory", "development", "--lead-number", "1",
                    "--from", path)
    assert code == 3
    code, out = run("--role", "dev-lead", "status", "write", "--factory", "development", "--lead-number", "2",
                    "--set", "state=running")
    assert code == 1 and "reason" in out["missing"]
    code, out = run("--role", "dev-lead", "status", "write", "--factory", "development", "--area", "api",
                    "--lead-number", "2", "--from", path)
    assert code == 3  # dev-lead has no area
    code, out = run("--role", "dev-lead", "status", "write", "--factory", "development", "--lead-number", "2",
                    "--from", path, "--set", "state=sleepy")
    assert code == 1 and out["invalid"]


def test_area_leads_write_only_their_area(run, ns_root, write_file):
    write_agents(ns_root, [agent("api-lead", "lead", "development", 1, area="api"),
                           agent("web-lead", "lead", "development", 1, area="web")])
    path = write_file("status.json", json.dumps(STATUS))
    code, out = run("--role", "api-lead", "status", "write", "--factory", "development", "--area", "api",
                    "--lead-number", "1", "--from", path)
    assert code == 0 and out["path"] == "factories/development/status-api.json"
    code, out = run("--role", "web-lead", "status", "write", "--factory", "development", "--area", "api",
                    "--lead-number", "1", "--from", path)
    assert code == 3
    code, out = run("--role", "api-lead", "status", "write", "--factory", "development", "--area", "../../../x",
                    "--lead-number", "1", "--from", path)
    assert code == 2
    assert not (ns_root / "factories" / "x.json").exists()


def test_bad_request_is_a_finding_and_the_rest_is_built(run, ns_root, write_file):
    rid = make_request(run, write_file)
    run("--role", "orchestrator", "number", "give", "R", "--for", rid, "--hash", "b" * 64)
    bad = ns_root / "requests" / "dev-lead-20261230T100000Z-bbbb.md"
    bad.write_text("---\nid: x\n   broken: indent\n---\n")
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "waiting")
    assert code == 1 and out["findings"][0]["what"] == "requests/dev-lead-20261230T100000Z-bbbb.md"
    assert [i["request"] for i in waiting(ns_root)["items"]] == [rid]


def test_kinds_orchestrator_and_steward_only_by_name(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "coder-9", "--thread", "cmsg_01C",
                    "--model", "opus", "--kind", "orchestrator")
    assert code == 2
    code, out = run("--role", "orchestrator", "agents", "set", "coder-9", "--thread", "cmsg_01C",
                    "--model", "opus", "--kind", "steward")
    assert code == 2
    code, out = run("--role", "orchestrator", "agents", "set", "steward", "--thread", "cmsg_01S",
                    "--model", "opus", "--kind", "lead")
    assert code == 2
    # a hand-edited agents.json can't make a worker the orchestrator either
    write_agents(ns_root, [agent("coder-9", "orchestrator", "development", 1)])
    code, out = run("--role", "coder-9", "ledger", "append", "change", "--source", "file:c.md", "--hash", "c" * 64,
                    "--set", "change=orchestrator-20261230T090000Z-aaaa")
    assert code == 3


def test_agents_area(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "api-lead", "--thread", "cmsg_01A", "--model", "opus",
                    "--factory", "development", "--kind", "lead", "--area", "api")
    assert code == 0
    data = json.loads((ns_root / "status/agents.json").read_text())
    assert data["agents"][0]["area"] == "api"


def test_tool_result_recorded_and_kept_by_rebuild(run, ns_root, effective_stub):
    (ns_root / "nightshift.yaml").write_text("services:\n  code_host: example-host\n")
    run("--role", "orchestrator", "status", "rebuild", "--only", "tools")
    code, out = run("--role", "orchestrator", "status", "tool-result", "code_host", "--ok")
    assert code == 0 and out["written"]
    code, out = run("--role", "orchestrator", "status", "tool-result", "code_host", "--error",
                    "rate: 403 from the code host", now="2026-12-30T11:00:00Z")
    assert code == 0
    run("--role", "orchestrator", "status", "rebuild", "--only", "tools", now="2026-12-30T12:00:00Z")
    tool = json.loads((ns_root / "status/tools.json").read_text())["tools"][0]
    assert tool == {"name": "code_host", "role": "code_host", "last_success_at": NOW,
                    "last_error_at": "2026-12-30T11:00:00Z", "last_error": "rate: 403 from the code host"}
    assert run("--role", "orchestrator", "status", "tool-result", "nope", "--ok")[0] == 4
    assert run("--role", "dev-lead", "status", "tool-result", "code_host", "--ok")[0] == 3
    assert run("--role", "orchestrator", "status", "tool-result", "code_host")[0] == 2


def test_agents_end_keeps_the_entry_and_its_start(run, ns_root):
    """An ended agent stays in agents.json (state archived) so the day's starts can be counted."""
    code, _ = run("--role", "orchestrator", "agents", "set", "coder-1", "--thread", "cmsg_01Coder",
                  "--model", "opus", "--factory", "development", "--kind", "worker")
    assert code == 0
    code, out = run("--role", "orchestrator", "agents", "end", "coder-1")
    assert code == 0 and out["state"] == "archived" and out["ended_at"]
    entry = json.loads((ns_root / "status/agents.json").read_text())["agents"][0]
    assert entry["role"] == "coder-1" and entry["state"] == "archived" and entry["started_at"]
    # ending twice is a no-op; only the orchestrator ends agents; the named roles don't end
    assert run("--role", "orchestrator", "agents", "end", "coder-1")[1]["ended_at"] == out["ended_at"]
    assert run("--role", "dev-lead", "agents", "end", "coder-1")[0] == 3
    run("--role", "orchestrator", "agents", "set", "steward", "--thread", "cmsg_01Stew", "--model", "sonnet")
    assert run("--role", "orchestrator", "agents", "end", "steward")[0] == 3
    assert run("--role", "orchestrator", "agents", "end", "nobody")[0] == 4
    # an ended role holds no role: it no longer has a kind
    from nslib import records
    assert records.role_kind(ns_root, "coder-1") is None
    assert [a["role"] for a in records.load_agents(ns_root)] == ["steward"]
    assert len(records.load_agents(ns_root, include_ended=True)) == 2
    # a new start under the ended role is refused, so the earlier start keeps counting
    code, out = run("--role", "orchestrator", "agents", "set", "coder-1", "--thread", "cmsg_01Coder2",
                    "--model", "opus", "--factory", "development", "--kind", "worker")
    assert code == 3 and "new role name" in out["error"]["message"]
    code, out = run("--role", "orchestrator", "agents", "set", "coder-1", "--thread", "cmsg_01Coder",
                    "--model", "opus", "--factory", "development", "--kind", "worker")
    assert code == 3  # the same thread doesn't bring it back either
    run("--role", "orchestrator", "agents", "set", "dev-lead", "--thread", "cmsg_01Lead", "--model", "opus",
        "--factory", "development", "--kind", "lead")
    run("--role", "orchestrator", "agents", "end", "dev-lead")
    code, out = run("--role", "orchestrator", "agents", "raise-lead", "dev-lead", "--from", "1")
    assert code == 3 and "ended" in out["error"]["message"]
    assert run("--role", "orchestrator", "status", "rebuild", "--only", "agents")[0] == 0


def test_tools_keyed_by_what_is_behind_them(run, ns_root, effective_stub):
    """Two factories that name a tool the same don't share an entry; a factory's tool name maps to its key."""
    (ns_root / "nightshift.yaml").write_text("time_zone: UTC\nfactories: [development, content]\nservices: {}\n")
    effective_stub["development"] = {"tools": {"docs": {"connector": "drive"}}}
    effective_stub["content"] = {"tools": {"docs": {"connector": "notes"}}}
    run("--role", "orchestrator", "status", "rebuild", "--only", "tools")
    tools = json.loads((ns_root / "status/tools.json").read_text())["tools"]
    assert [t["name"] for t in tools] == ["connector:drive", "connector:notes"]
    code, out = run("--role", "orchestrator", "status", "tool-result", "docs", "--factory", "content", "--ok")
    assert code == 0 and out["name"] == "connector:notes"
    tools = {t["name"]: t for t in json.loads((ns_root / "status/tools.json").read_text())["tools"]}
    assert tools["connector:notes"]["last_success_at"] and tools["connector:drive"]["last_success_at"] is None
    assert run("--role", "orchestrator", "status", "tool-result", "nope", "--factory", "content", "--ok")[0] == 4
