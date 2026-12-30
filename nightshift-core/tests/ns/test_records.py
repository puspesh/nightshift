"""record write | append | check | check-brief | show."""

import json
from pathlib import Path

import pytest

from nslib import ids, records
from nslib.records import join_front_matter, read

from ns_helpers import NOW, agent, request_body, write_agents


def body_file(write_file, fields, name="in.md", body=""):
    return write_file(name, join_front_matter(fields, body))


def test_request_written_with_stamped_fields(run, ns_root, write_file):
    code, out = run("--role", "dev-lead", "--run", "dev-lead-20261230T095900Z-r1n1",
                    "record", "write", "request", "--from", body_file(write_file, request_body()))
    assert code == 0, out
    assert out["ok"] and out["command"] == "record write"
    assert out["path"] == f"requests/{out['id']}.md"
    fields, _ = read(ns_root / out["path"])
    assert fields["id"] == out["id"] and ids.parse_id(out["id"])[0] == "dev-lead"
    assert fields["role"] == "dev-lead" and fields["skill"] == records.skill_version()
    assert fields["written_at"] == NOW and fields["run"] == "dev-lead-20261230T095900Z-r1n1"
    assert out["hash"] == records.hashing.digest((ns_root / out["path"]).read_text())


def test_set_overrides_and_json_values(run, ns_root, write_file):
    code, out = run("--role", "dev-lead", "record", "write", "request",
                    "--from", body_file(write_file, request_body()),
                    "--set", "blocks=[\"a/v1/T1\"]", "--set", "short=Other label")
    assert code == 0, out
    fields, _ = read(ns_root / out["path"])
    assert fields["blocks"] == ["a/v1/T1"] and fields["short"] == "Other label"


def test_missing_required_fields_exit_1_and_listed(run, ns_root, write_file):
    fields = request_body()
    del fields["undo"], fields["why"]
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", body_file(write_file, fields))
    assert code == 1 and out["error"]["code"] == "check_failed"
    assert set(out["missing"]) == {"undo", "why"}
    assert not (ns_root / "requests").exists()


def test_conditional_required_fields(run, write_file):
    fields = request_body(kind="question")
    for k in ("what", "for", "hash", "undo", "expires_at", "evidence"):
        fields.pop(k)
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", body_file(write_file, fields))
    assert code == 1 and out["missing"] == ["question"]


def test_refuses_to_overwrite(run, ns_root, write_file, monkeypatch):
    path = body_file(write_file, request_body())
    fixed = "dev-lead-20261230T100000Z-aaaa"
    monkeypatch.setattr(ids, "new_id", lambda role, now=None, rand=None: fixed)
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", path)
    assert code == 0
    before = (ns_root / out["path"]).read_text()
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", path, "--set", "short=Changed")
    assert code == 3 and out["error"]["code"] == "refused"
    assert (ns_root / f"requests/{fixed}.md").read_text() == before


def test_task_id_from_fields_and_overwrite_refused(run, ns_root, write_file):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 1)])
    task = {"id": "pricing-toggle/v2/T3.1", "title": "Toggle", "plan_task": "T3.1", "stage": "ready",
            "stage_since": NOW, "blocked": False, "depends": [], "waits_on": [], "owner": None,
            "done_when": "tests pass"}
    path = body_file(write_file, task)
    code, out = run("--role", "dev-lead", "record", "write", "task", "--factory", "development", "--from", path)
    assert code == 2  # no lead number
    code, out = run("--role", "dev-lead", "record", "write", "task", "--factory", "development", "--from", path,
                    "--lead-number", "1")
    assert code == 0, out
    assert out["path"] == "factories/development/tasks/pricing-toggle__v2__T3.1.md"
    code, out = run("--role", "dev-lead", "record", "write", "task", "--factory", "development", "--from", path,
                    "--lead-number", "1")
    assert code == 3


@pytest.mark.parametrize("kind,role,factory,ok", [
    ("change", "orchestrator", None, True),
    ("change", "dev-lead", None, False),
    ("intake", "steward", "development", True),
    ("intake", "coder-1", "development", False),
    ("run-record", "dev-lead", "development", True),
    ("run-record", "dev-lead", "website", False),
    ("run-record", "coder-1", "development", False),
    ("steward-report", "steward", None, True),
    ("steward-report", "orchestrator", None, False),
])
def test_writer_rules(run, ns_root, write_file, kind, role, factory, ok):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 1),
                           agent("coder-1", "worker", "development")])
    args = ["--role", role, "record", "write", kind, "--from", body_file(write_file, {"short": "x"})]
    if factory:
        args += ["--factory", factory]
    if kind == "run-record":
        args += ["--lead-number", "1"]
    code, out = run(*args)
    if ok:
        assert code in (0, 1), out  # allowed: at most the fields are missing
    else:
        assert code == 3 and out["error"]["code"] == "refused", out


def test_factory_needed(run, write_file):
    code, out = run("--role", "orchestrator", "record", "write", "intake", "--from", body_file(write_file, {}))
    assert code == 2


CHECKPOINT = {"agent": "cmsg_01Example", "last_event": "orchestrator-20261230T090000Z-aaaa",
              "opening": "Lead of development.", "pointers": ["plans/x"], "unresolved": []}


def test_checkpoint_needs_current_lead_number(run, ns_root, write_file):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 2)])
    path = body_file(write_file, CHECKPOINT)
    code, out = run("--role", "dev-lead", "record", "write", "checkpoint", "--from", path, "--lead-number", "1")
    assert code == 3 and "stale lead number" in out["error"]["message"]
    code, out = run("--role", "dev-lead", "record", "write", "checkpoint", "--from", path, "--lead-number", "2")
    assert code == 0, out
    assert out["path"] == "agents/dev-lead/state.md"
    # rewritten in place by the same holder
    code, out = run("--role", "dev-lead", "record", "write", "checkpoint", "--from", path,
                    "--lead-number", "2", "--set", "unresolved=[\"one\"]")
    assert code == 0
    assert read(ns_root / "agents/dev-lead/state.md")[0]["unresolved"] == ["one"]
    assert read(ns_root / "agents/dev-lead/state.md")[0]["lead_number"] == 2


def test_checkpoint_size_and_kind(run, ns_root, write_file):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 1),
                           agent("coder-1", "worker", "development")])
    big = body_file(write_file, CHECKPOINT, body="x" * 5000)
    code, out = run("--role", "dev-lead", "record", "write", "checkpoint", "--from", big, "--lead-number", "1")
    assert code == 1 and out["bytes"] > 4096
    assert not (ns_root / "agents/dev-lead/state.md").exists()
    code, out = run("--role", "coder-1", "record", "write", "checkpoint",
                    "--from", body_file(write_file, CHECKPOINT), "--lead-number", "1")
    assert code == 3


def test_check_and_show(run, ns_root, write_file):
    code, out = run("--role", "dev-lead", "record", "write", "request",
                    "--from", body_file(write_file, request_body()))
    rid, rel = out["id"], out["path"]
    code, out = run("record", "check", str(ns_root / rel))
    assert code == 0 and out["findings"] == []
    code, out = run("record", "show", rid)
    assert code == 0 and out["kind"] == "request" and out["fields"]["id"] == rid
    code, out = run("record", "show", "dev-lead-20991230T100000Z-zzzz")
    assert code == 4

    # a hand-written record with a wrong id and a missing field
    bad = ns_root / "requests" / "dev-lead-20261230T100000Z-bbbb.md"
    fields = request_body(id="dev-lead-20261230T100000Z-cccc", skill="0.1.0", written_at=NOW, role="dev-lead")
    del fields["why"]
    bad.write_text(join_front_matter(fields))
    code, out = run("record", "check", str(bad), "requests/nope.md")
    assert code == 1
    problems = {(f["field"], f["problem"]) for f in out["findings"]}
    assert ("why", "missing") in problems
    assert ("id", "id does not match the file name") in problems
    assert (None, "no such file") in problems


def test_check_brief(run, write_file):
    brief = {"skill": "0.1.0", "written_at": NOW, "role": "dev-lead", "agent_role": "coder-1",
             "kind": "worker", "tools": ["code"], "principles": ["P1"], "announcements": [],
             "report_to": "dev-lead"}
    code, out = run("record", "check-brief", "--from", body_file(write_file, brief))
    assert code == 1 and {f["field"] for f in out["findings"]} == {"task", "plan", "done_when", "touches", "deadline"}
    brief.update({"task": "a/v1/T1", "plan": "docs/plans/a/", "done_when": "tests pass",
                  "touches": ["src/a.py"], "deadline": NOW})
    code, out = run("record", "check-brief", "--from", body_file(write_file, brief))
    assert code == 0, out
    brief["kind"] = "lead"
    code, out = run("record", "check-brief", "--from", body_file(write_file, brief))
    assert code == 1 and {f["field"] for f in out["findings"]} == {"lead_number", "factory"}


RUN = {"policy_hash": "a" * 64, "trigger": {"kind": "request"}, "timeline": [{"at": NOW, "stage": "plan"}],
       "decisions": [], "ledger_events": [], "lessons": [], "result": None}


def test_run_record_append_only_grows(run, ns_root, write_file):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 1), agent("dev-lead-2", "lead", "website", 1)])
    code, out = run("--role", "dev-lead", "record", "write", "run-record", "--factory", "development",
                    "--lead-number", "1", "--from", body_file(write_file, RUN))
    assert code == 0, out
    rid = out["id"]
    assert out["path"] == f"factories/development/runs/2026-12/{rid}.md"
    code, out = run("--role", "dev-lead", "record", "append", "run-record", rid, "--lead-number", "1",
                    "--set", 'timeline={"at": "2026-12-30T11:00:00Z", "stage": "build"}',
                    "--set", 'decisions=["D1", "D2"]')
    assert code == 0, out
    assert out["added"] == {"timeline": 1, "decisions": 2}
    fields, _ = read(ns_root / out["path"])
    assert [t["stage"] for t in fields["timeline"]] == ["plan", "build"]
    assert fields["decisions"] == ["D1", "D2"]
    code, out = run("--role", "dev-lead", "record", "append", "run-record", rid, "--lead-number", "1", "--set", "policy_hash=x")
    assert code == 2
    code, out = run("--role", "dev-lead-2", "record", "append", "run-record", rid, "--lead-number", "1", "--set", "decisions=[\"D3\"]")
    assert code == 3
    code, out = run("--role", "dev-lead", "record", "append", "run-record", rid, "--lead-number", "1", "--set", "result=done")
    assert code == 0
    code, out = run("--role", "dev-lead", "record", "append", "run-record", rid, "--lead-number", "1", "--set", "decisions=[\"D4\"]")
    assert code == 3 and "closed" in out["error"]["message"]


def test_replaced_lead_cannot_touch_its_old_run(run, ns_root, write_file):
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 1)])
    code, out = run("--role", "dev-lead", "record", "write", "run-record", "--factory", "development",
                    "--lead-number", "1", "--from", body_file(write_file, RUN))
    rid = out["id"]
    write_agents(ns_root, [agent("dev-lead", "lead", "development", 2)])  # replaced
    code, out = run("--role", "dev-lead", "record", "append", "run-record", rid, "--lead-number", "1",
                    "--set", "result=done")
    assert code == 3 and "stale lead number" in out["error"]["message"]
    code, out = run("--role", "dev-lead", "record", "append", "run-record", rid, "--lead-number", "2",
                    "--set", "result=banana")
    assert code == 2


@pytest.mark.parametrize("factory", ["../../escape", "Dev", "a/b", ".."])
def test_names_that_become_paths_are_checked(run, ns_root, write_file, factory):
    code, out = run("--role", "orchestrator", "record", "write", "intake", "--factory", factory,
                    "--from", body_file(write_file, {"short": "x"}))
    assert code == 2 and "not a valid name" in out["error"]["message"]
    assert not any(ns_root.parent.rglob("intake"))


def test_enum_values_checked_on_write(run, write_file):
    code, out = run("--role", "dev-lead", "record", "write", "request",
                    "--from", body_file(write_file, request_body()), "--set", "kind=banana")
    assert code == 1 and out["invalid"][0].startswith("kind='banana'")
    code, out = run("--role", "dev-lead", "record", "write", "request",
                    "--from", body_file(write_file, request_body()), "--set", "urgency=whenever")
    assert code == 0  # whenever is a real urgency


def test_unreadable_record_named_in_check(run, ns_root):
    bad = ns_root / "requests" / "dev-lead-20261230T100000Z-bbbb.md"
    bad.parent.mkdir(parents=True)
    bad.write_text("---\nid: x\n   broken: indent\nshort: y\n---\n")
    code, out = run("record", "check", str(bad))
    assert code == 1 and out["findings"][0]["problem"].startswith("unreadable")


REPORT = {"run_at": NOW, "checks": [], "flags": [], "proposals": [], "counts_per_action": {}}


def test_steward_reports_numbered_within_a_day(run, ns_root, write_file):
    paths = []
    for t in (NOW, "2026-12-30T11:00:00Z", "2026-12-30T12:00:00Z"):
        code, out = run("--role", "steward", "record", "write", "steward-report",
                        "--from", body_file(write_file, REPORT), now=t)
        assert code == 0, out
        paths.append(out["path"])
    assert paths == ["steward/2026-12-30.md", "steward/2026-12-30-2.md", "steward/2026-12-30-3.md"]
    latest = json.loads((ns_root / "steward/latest.json").read_text())
    assert latest["written_at"] == "2026-12-30T12:00:00Z"
    code, out = run("record", "check", *[str(ns_root / p) for p in paths])
    assert code == 0, out
