"""factory-end T2: /factory <name> end through the change path (acceptance checks 1 to 4).

The project (end_support.py) has two made-up factories: dev holds open tasks, requests, a pending check,
a schedule, a tool grant, an announcement, a context doc and a checkpoint; content waits on dev's work.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apply_helpers import approve, drive, ok, run, validate
from end_support import CONTENT_TASK, DEV_TASKS, build, propose_end, schedules_on
from nslib import adapters, announce, ledger, records
from nslib import apply as apply_mod
from nslib.effective import read_change

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

CORE = Path(__file__).resolve().parents[2]
END_FIELDS = {"factory", "condition_met", "tasks", "requests", "effects", "schedules", "tools", "outside", "docs",
              "announcements", "agents"}
TEMPORARY = "factory: dev\nasks_per_day: 3\nlifetime: temporary\nends_when:\n  date: \"2026-12-29\"\n"
NOT_YET = TEMPORARY.replace("2026-12-29", "2027-01-05")


def change_schema():
    schemas = [json.loads(p.read_text()) for p in (CORE / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((CORE / "schemas" / "records" / "change.json").read_text())
    return jsonschema.Draft202012Validator(s, registry=registry)


@pytest.fixture
def outside_adapter(tmp_path, monkeypatch):
    """The project's code host adapter, installed: it declares a row outside nightshift and makes branches."""
    folder = tmp_path / "adapters" / "code_host" / "example-host"
    folder.mkdir(parents=True)
    (folder / "adapter.py").write_text("def cli(argv, ctx):\n    return {}\n")
    (folder / "adapter.yaml").write_text("adapter: example-host\nrole: code_host\noperations: [create_branch]\n"
                                         "outside_rows:\n  - \"a made-up deploy key the factory added\"\n")
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "adapters" / role, *real(role)])


def end_block(root, cid):
    return read_change(root, cid)[0]["end"]


# ---- 1. the end block -------------------------------------------------------------------------------


def test_end_block_lists_everything_dev_holds(tmp_path, outside_adapter):
    root = build(tmp_path)
    code, out = propose_end(root, tmp_path, docs_to={"factories/dev/context/notes.md": "editor"})
    assert code == 0, out
    fields, body, files, _ = read_change(root, out["id"])
    assert out["path"] == f"changes/{out['id']}.md"  # the project's changes/, not the factory folder
    end = fields["end"]
    assert set(end) == END_FIELDS and end["factory"] == "dev" and end["condition_met"] is None
    # content's task links to T1, so T1 goes to content; T2 closes.
    assert end["tasks"] == [{"task": DEV_TASKS[0], "to": "content"}, {"task": DEV_TASKS[1], "to": "close"}]
    topics = {records.read(root / "requests" / f"{r['request']}.md")[0].get("topic") for r in end["requests"]}
    assert "dev:staging-check" in topics
    assert [e["effect_type"] for e in end["effects"]] == ["merge_code_pr"] and end["effects"][0]["to"] == "orchestrator"
    assert end["schedules"] and all(s.startswith("dev:") for s in end["schedules"])
    assert end["tools"] == ["code"]
    assert {o["kind"] for o in end["outside"]} == {"service-row", "look"}
    assert {"path": "factories/dev/context/notes.md", "action": "hand-over", "to": "editor"} in end["docs"]
    assert {"path": "agents/lead/state.md", "action": "archive", "to": None} in end["docs"]
    assert len(end["announcements"]) == 1 and end["agents"] == ["lead"]
    # The change validates against change.json; the card's diff shows the end.
    assert not [e.message for e in change_schema().iter_errors(json.loads(json.dumps(fields)))]
    assert "end dev: 1 task(s) handed over, 1 closed" in out["diff"] and "folder archived" in out["diff"]
    # It carries only nightshift.yaml, without dev.
    assert set(files) == {"nightshift.yaml"}
    assert records.parse_yaml(files["nightshift.yaml"])["factories"] == ["content"]


def test_end_refuses_files_a_wrong_factory_and_an_unknown_one(tmp_path):
    root = build(tmp_path)
    req = tmp_path / "bad.md"
    req.write_text("---\ncommand: /factory dev end\n---\n```yaml path=factories/dev/factory.yaml\nfactory: dev\n```\n")
    assert run(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)[0] == 2
    code, _ = propose_end(root, tmp_path, name="dev", command="/factory content end")
    assert code == 2
    assert propose_end(root, tmp_path, name="nope")[0] == 4
    code, err = propose_end(root, tmp_path, tasks_to={DEV_TASKS[1]: "nope"})
    assert code == 2 and "tasks_to" in err["error"]["message"]


# ---- 2. the class -------------------------------------------------------------------------------------


def test_an_end_needs_the_owners_approval_until_ends_when_is_met(tmp_path):
    root = build(tmp_path, dev_factory=NOT_YET)
    out = propose_end(root, tmp_path)[1]
    cond = end_block(root, out["id"])["condition_met"]
    assert cond["met"] is False and cond["ends_when"] == "date"  # end-check ran at propose time
    assert out["class"] == "loosen"
    assert validate(root, out["id"])[0] == 0
    code, err = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 3 and "approval" in err["error"]["message"]


def test_an_end_whose_ends_when_is_met_is_a_tightening(tmp_path):
    root = build(tmp_path, dev_factory=TEMPORARY)
    out = propose_end(root, tmp_path)[1]
    assert out["class"] == "tighten" and "ends_when is met" in out["class_rule"]
    cond = end_block(root, out["id"])["condition_met"]
    assert cond["met"] is True and cond["ends_when"] == "date" and cond["evidence"]
    record = json.loads(json.dumps(read_change(root, out["id"])[0]))
    assert not [e.message for e in change_schema().iter_errors(record)]


def test_an_always_on_factory_has_no_condition_and_needs_approval(tmp_path):
    root = build(tmp_path)
    out = propose_end(root, tmp_path)[1]
    assert end_block(root, out["id"])["condition_met"] is None and out["class"] == "loosen"


def test_the_proposal_cannot_claim_the_condition(tmp_path):
    root = build(tmp_path, dev_factory=NOT_YET)
    claim = {"met": True, "ends_when": "date", "evidence": "said so", "checked_at": "2026-12-30T09:00:00Z"}
    assert propose_end(root, tmp_path, condition_met=claim)[0] == 2


# ---- 3. the validator ---------------------------------------------------------------------------------


def findings(root, cid):
    code, out = validate(root, cid)
    return code, [f for f in out.get("findings") or [] if f["rule"] == "provides"]


def test_validator_passes_when_the_waiting_task_is_handed_over(tmp_path):
    root = build(tmp_path)
    out = propose_end(root, tmp_path)[1]
    assert findings(root, out["id"]) == (0, [])


def test_validator_refuses_a_dangling_provides(tmp_path):
    root = build(tmp_path, link=False)  # content depends on dev:api-ready, links no task
    out = propose_end(root, tmp_path)[1]
    assert all(t["to"] == "close" for t in end_block(root, out["id"])["tasks"])
    code, found = findings(root, out["id"])
    assert code == 1 and len(found) == 1
    assert "dev:api-ready" in found[0]["message"] and "content" in found[0]["path"]
    code, err = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 1  # nothing applies with findings
    # Naming a hand-over clears it.
    again = propose_end(root, tmp_path, tasks_to={DEV_TASKS[1]: "content"})[1]
    assert findings(root, again["id"]) == (0, [])


# ---- 4. apply -----------------------------------------------------------------------------------------


def apply_end(root, tmp_path, monkeypatch=None, crash_at=None, **front):
    out = propose_end(root, tmp_path, **front)[1]
    assert validate(root, out["id"])[0] == 0
    if out["class"] == "loosen":
        approve(root, out["id"], out["hash"], factory="dev")
    if crash_at:
        real = apply_mod.end_step

        def crash(ctx, do, *a):
            if do == crash_at:
                raise RuntimeError("thread stopped")
            return real(ctx, do, *a)

        monkeypatch.setattr(apply_mod, "end_step", crash)
        args = ["change", "apply", out["id"]]
        for _ in range(20):
            code, res = run(root, "orchestrator", *args)
            if code == 10:
                break
            assert code == 0, res
            args = ["change", "apply", out["id"], "--did", res["waiting_on"]["step"]]
        assert code == 10
        monkeypatch.setattr(apply_mod, "end_step", real)
    return out


def test_apply_runs_every_step_and_archives_the_factory(tmp_path, outside_adapter, monkeypatch):
    root = build(tmp_path)
    before = end_block(root, propose_end(root, tmp_path)[1]["id"])
    out = apply_end(root, tmp_path, monkeypatch, crash_at="agents",
                    docs_to={"factories/dev/context/notes.md": "editor"})
    fields, _, _, _ = read_change(root, out["id"])
    assert fields["status"] == "applying"  # stopped halfway
    resumed = ok(root, "orchestrator", "change", "resume")
    assert out["id"] in [r["change"] if isinstance(r, dict) else r for r in resumed["resumed"]] or resumed["waiting"]
    drive(root, out["id"], factory="dev")
    fields, _, _, _ = read_change(root, out["id"])
    assert fields["status"] == "active"
    done = [s["do"] for s in fields["steps"]]
    assert done == ["ledger", "tasks", "requests", "effects", "announcements", "schedules-off", "tools", "outside",
                    "docs", "docs-hand-over", "agents", "report", "archive", "files", "status", "active"]
    assert all(s.get("done_at") for s in fields["steps"])

    archived = root / "archive" / "dev-2026-12-30"
    assert archived.is_dir() and not (root / "factories" / "dev").exists()
    assert (archived / "final-report.md").is_file() and (archived / "tasks").is_dir()
    assert (archived / "ended-docs" / "agents" / "lead" / "state.md").is_file()
    # The handed-over doc left the folder before the archive move, and its new owner is told that path.
    assert (root / "context" / "dev" / "notes.md").read_text() == "# Notes\n"
    assert not (archived / "context" / "notes.md").exists()
    told = next(s for s in fields["steps"] if s["do"] == "docs-hand-over")
    assert "context/dev/notes.md to editor" in told["step"]
    assert records.parse_yaml((root / "nightshift.yaml").read_text())["factories"] == ["content"]
    # No schedule or tool grant of dev left on.
    assert not [s for s in schedules_on(root) if s.get("factory") == "dev"]
    tools = records.read_json(root / "status" / "tools.json")
    assert "dev" not in json.dumps(tools.get("tools") or tools)
    # Requests withdrawn in the ledger, citing the change's hash.
    withdrawn = {e["request"]: e for e in ledger.events(root, kind="withdrawn")}
    for r in before["requests"]:
        assert withdrawn[r["request"]]["hash"] == out["hash"]
    # Agents ended, the task handed to content, the announcement ended, the outside to-dos raised.
    lead = next(a for a in records.load_agents(root, include_ended=True) if a["role"] == "lead")
    assert lead["state"] == records.ENDED and not [a for a in records.load_agents(root) if a["role"] == "lead"]
    intake = [records.read(p)[0] for p in (root / "factories" / "content" / "intake").glob("*.md")]
    assert [(i["from_factory"], i["from_task"]) for i in intake] == [("dev", DEV_TASKS[0])]
    now = records.parse_time("2026-12-30T10:00:00Z")
    assert not [a for a in announce.all_announcements(root, now) if a["state"] == "active"]
    topics = [records.read(p)[0].get("topic") for p in (root / "requests").glob("*.md")]
    assert topics.count("end:dev:1") == 1 and topics.count("end:dev:2") == 1
    # content's own task is untouched.
    assert (root / "factories" / "content" / "tasks" / (CONTENT_TASK.replace("/", "__") + ".md")).is_file()


def test_every_end_step_is_safe_to_repeat(tmp_path, outside_adapter):
    root = build(tmp_path)
    out = apply_end(root, tmp_path)
    drive(root, out["id"], factory="dev")
    snapshot = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
    fields, _, files, _ = read_change(root, out["id"])
    from types import SimpleNamespace
    ctx = SimpleNamespace(root=root, role="orchestrator", run=None, command="change apply",
                          now=records.parse_time("2026-12-30T10:00:00Z"))
    for do, by, _ in apply_mod.end_steps(fields):
        if by == "ns" and do != "active":
            apply_mod.end_step(ctx, do, out["id"], fields, files, {"do": do})
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()) == snapshot


def test_a_temporary_factory_past_its_date_ends_at_once(tmp_path):
    root = build(tmp_path, dev_factory=TEMPORARY)
    out = apply_end(root, tmp_path)
    assert out["class"] == "tighten"
    drive(root, out["id"], factory="dev")
    assert (root / "archive" / "dev-2026-12-30").is_dir()
    assert not [e for e in ledger.events(root, kind="approval") if e.get("hash") == out["hash"]]
