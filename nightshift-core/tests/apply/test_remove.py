"""factory-end T2: /factory remove through the change path (acceptance check 6)."""

from __future__ import annotations

from apply_helpers import approve, drive, ok, run, validate
from end_support import build, propose_remove, schedules_on
from nslib import apply as apply_mod
from nslib import ledger, records
from nslib.effective import read_change


def test_remove_proposes_one_project_change_for_everything(tmp_path):
    root = build(tmp_path)
    code, out = propose_remove(root, tmp_path)
    assert code == 0, out
    assert out["class"] == "loosen" and out["class_rule"].startswith("remove")
    fields, _, files, _ = read_change(root, out["id"])
    assert fields["factory"] is None and out["path"] == f"changes/{out['id']}.md"
    rm = fields["remove"]
    assert [e["factory"] for e in rm["ends"]] == ["dev", "content"]
    on = {s["id"] for s in schedules_on(root)}
    assert set(rm["schedules"]) == on and any(s.startswith("project:steward") for s in on)
    assert rm["agents"] == ["steward"]
    assert rm["todos"] and all(t["undo"] for t in rm["todos"])
    assert records.parse_yaml(files["nightshift.yaml"])["factories"] == []
    assert "remove" in out["diff"]


def test_remove_is_a_project_change(tmp_path):
    root = build(tmp_path)
    req = tmp_path / "rm.md"
    req.write_text("---\ncommand: /factory remove\n---\n")
    assert run(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)[0] == 2


def test_applying_remove_leaves_no_schedule_on_and_every_factory_archived(tmp_path):
    root = build(tmp_path)
    out = propose_remove(root, tmp_path)[1]
    assert validate(root, out["id"])[0] == 0, validate(root, out["id"])[1]
    code, err = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 3 and "approval" in err["error"]["message"]  # always the owner's approval
    approve(root, out["id"], out["hash"])
    drive(root, out["id"])
    fields, _, _, _ = read_change(root, out["id"])
    assert fields["status"] == "active"
    steps = [s["do"] for s in fields["steps"]]
    assert steps.index("archive:content") < steps.index("schedules-off") < steps.index("steward")
    assert steps[-5:] == ["steward", "undo-todos", "files", "status", "active"]
    for name in ("dev", "content"):
        assert (root / "archive" / f"{name}-2026-12-30" / "final-report.md").is_file()
        assert not (root / "factories" / name).exists()
    assert schedules_on(root) == []
    assert apply_mod.removed(root) == out["id"]
    # A rebuild later still leaves the steward's run off.
    ok(root, "orchestrator", "status", "rebuild")
    assert schedules_on(root) == []
    agents = records.load_agents(root)
    assert not [a for a in agents if a["role"] in ("steward", "lead", "editor")]
    # nightshift/ and the ledger stay, as the record; the undo to-dos are raised once each.
    assert (root / "nightshift.yaml").is_file() and ledger.events(root, kind="change")
    topics = [records.read(p)[0].get("topic") for p in (root / "requests").glob("*.md")]
    undo = [t for t in topics if t and t.startswith("remove:")]
    assert undo and len(undo) == len(set(undo)) == len(fields["remove"]["todos"])


def test_a_later_init_starts_over_and_switches_the_steward_back_on(tmp_path):
    root = build(tmp_path)
    out = propose_remove(root, tmp_path)[1]
    validate(root, out["id"])
    approve(root, out["id"], out["hash"])
    drive(root, out["id"])
    assert apply_mod.removed(root) == out["id"]
    body = (tmp_path / "init.md").read_text()  # the first init's proposal, as end_support wrote it
    again = tmp_path / "init-again.md"
    again.write_text(body)
    init = ok(root, "orchestrator", "init", "--from", again)
    assert "principles.md" not in str(read_change(root, init["change"])[0].get("moves") or {})
    validate(root, init["change"])
    approve(root, init["change"], init["hash"])
    drive(root, init["change"])
    assert apply_mod.removed(root) is None
    assert [s["role"] for s in schedules_on(root)] == ["steward", "steward"]
    assert (root / "archive" / "dev-2026-12-30").is_dir()  # the record stays
    code, _ = run(root, "orchestrator", "init", "--from", again)
    assert code == 3  # set up again, so never twice
