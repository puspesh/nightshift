"""End to end on a made-up project: init, new, a tightening, a loosening, a half-applied change, pause."""

from __future__ import annotations

from pathlib import Path

import pytest

from apply_helpers import (SOURCE, approve, block, drive, make_type, nightshift_yaml, ok, run, validate,
                           write)
from nslib import apply as apply_mod
from nslib import ledger, records
from nslib.effective import read_change

OLD_PRINCIPLES = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n| P2 | Evidence first. |\n"


@pytest.fixture
def files(tmp_path):
    """Project files with a principles.md at the top, and no nightshift/ yet."""
    top = tmp_path / "project-files"
    top.mkdir()
    (top / "principles.md").write_text(OLD_PRINCIPLES)
    return top


def init_project(files) -> Path:
    root = files / "nightshift"
    new_principles = OLD_PRINCIPLES.replace("# Principles", "# Principles (changed only with the owner's approval)")
    body = write(files.parent / "init.md", {"short": "Set up nightshift"},
                 block("nightshift.yaml", nightshift_yaml()) + "\n" + block("principles.md", new_principles))
    out = ok(root, "orchestrator", "init", "--from", body)
    assert out["class"] == "loosen"
    cid = out["change"]
    code, _ = run(root, "orchestrator", "change", "apply", cid)
    assert code == 3  # no validator output yet
    assert validate(root, cid)[0] == 0
    code, err = run(root, "orchestrator", "change", "apply", cid)
    assert code == 3 and "approval" in err["error"]["message"]  # a loosening waits for the owner
    approve(root, cid, out["hash"])
    drive(root, cid)
    return root


def new_factory(root, files, name="dev") -> str:
    tdir = make_type(files.parent / "master" / "types" / "devtype")
    req = write(files.parent / f"new-{name}.md", {"command": "/factory new devtype", "short": f"New {name}",
                                                  "type_from": str(tdir), "type_source": SOURCE},
                block(f"factories/{name}/factory.yaml", f"factory: {name}\nasks_per_day: 5\n"))
    out = ok(root, "orchestrator", "change", "propose", "--factory", name, "--from", req)
    assert out["class"] == "loosen"
    assert validate(root, out["id"])[0] == 0, validate(root, out["id"])[1]
    approve(root, out["id"], out["hash"], factory=None)
    drive(root, out["id"], factory=name)
    return out["id"]


def propose(root, files, name, text, command, tag):
    req = write(files.parent / f"{tag}.md", {"command": command, "short": command[:40]},
                block(f"factories/{name}/factory.yaml", text))
    return ok(root, "orchestrator", "change", "propose", "--factory", name, "--from", req)


def test_init_sets_up_and_moves_principles(files):
    root = init_project(files)
    assert (root / "principles.md").read_text().startswith("# Principles (changed only")
    assert "Moved to nightshift/principles.md" in (files / "principles.md").read_text()
    for name in ("agents", "waiting", "schedules", "tools"):
        assert (root / "status" / f"{name}.json").is_file()
    sched = records.read_json(root / "status" / "schedules.json")["schedules"]
    assert [s["role"] for s in sched] == ["steward", "steward"]  # the daily run and the daily report
    events = ledger.events(root, kind="change")
    assert len(events) == 1
    _, body = records.read(root / events[0]["path"])
    assert "path=nightshift.yaml" in body and "path=principles.md" in body
    assert ok(root, "orchestrator", "config", "check-hash", "--all")["matches"] is True
    code, _ = run(root, "orchestrator", "init", "--from", files.parent / "init.md")
    assert code == 3  # never twice


def test_new_factory_copies_the_type_and_starts_its_lead(files):
    root = init_project(files)
    cid = new_factory(root, files)
    fdir = root / "factories" / "dev"
    assert (fdir / "type" / "type.yaml").is_file() and (fdir / "POLICY.md").is_file()
    lock = records.parse_yaml((fdir / "type.lock.yaml").read_text())
    assert lock["change"] == cid and lock["source"]["repo"] == SOURCE["repo"]
    assert "dev" in records.parse_yaml((root / "nightshift.yaml").read_text())["factories"]
    assert any(a["role"] == "lead" and a["factory"] == "dev" for a in records.load_agents(root))
    assert ok(root, "orchestrator", "config", "check-hash", "--all")["matches"] is True
    todos = ok(root, "orchestrator", "setup", "todos", "--factory", "dev")["todos"]
    assert {"morning-run", "adapter-example-host", "code-sign-in"} <= {t["step"] for t in todos}
    assert "never-raised" not in {t["step"] for t in todos}  # tool:<name> only for a tool in tools
    assert all(t["request"] for t in todos)


def test_tightening_applies_at_once(files):
    root = init_project(files)
    new_factory(root, files)
    out = propose(root, files, "dev", "factory: dev\nasks_per_day: 2\n", "/factory dev lower asks to 2", "t")
    assert out["class"] == "tighten"
    assert validate(root, out["id"])[0] == 0
    drive(root, out["id"], factory="dev")  # no approval needed
    fields, _, _, _ = read_change(root, out["id"])
    assert fields["status"] == "active" and "approval" not in fields
    assert "asks_per_day: 2" in (root / "factories/dev/factory.yaml").read_text()


def test_loosening_waits_for_approval_and_shows_in_policy(files):
    root = init_project(files)
    new_factory(root, files)
    out = propose(root, files, "dev", "factory: dev\nasks_per_day: 9\n", "/factory dev raise asks to 9", "l")
    assert out["class"] == "loosen"
    assert validate(root, out["id"])[0] == 0
    code, err = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 3 and out["hash"] in err["error"]["message"]
    assert "asks_per_day: 5" in (root / "factories/dev/factory.yaml").read_text()
    approve(root, out["id"], out["hash"], factory="dev")
    drive(root, out["id"], factory="dev")
    policy = (root / "factories/dev/POLICY.md").read_text()
    assert "`asks_per_day`" in policy.split("## Exceptions above the type")[1].split("##")[0]


def test_half_applied_change_finishes_on_next_wake(files, monkeypatch):
    root = init_project(files)
    new_factory(root, files)
    out = propose(root, files, "dev", "factory: dev\nasks_per_day: 1\n", "/factory dev lower asks to 1", "h")
    validate(root, out["id"])
    real = apply_mod._ns_step

    def crash(ctx, do, *a):
        if do == "policy":
            raise RuntimeError("thread stopped")
        return real(ctx, do, *a)

    monkeypatch.setattr(apply_mod, "_ns_step", crash)
    code, _ = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 10
    fields, _, _, _ = read_change(root, out["id"])
    assert fields["status"] == "applying"
    done = [s["do"] for s in fields["steps"] if s["done_at"]]
    assert done == ["ledger", "files"]
    monkeypatch.setattr(apply_mod, "_ns_step", real)
    res = ok(root, "orchestrator", "change", "resume")
    assert res["waiting"] and res["waiting"][0]["waiting_on"]["step"] == "notify"
    ok(root, "orchestrator", "change", "apply", out["id"], "--did", "notify")
    assert ok(root, "orchestrator", "change", "resume") == {"ok": True, "command": "change resume",
                                                            "resumed": [], "waiting": [], "paused": {}}
    assert len([e for e in ledger.events(root, kind="change") if e["change"] == out["id"]]) == 1


def test_old_proposal_cannot_undo_a_newer_change(files):
    root = init_project(files)
    new_factory(root, files)
    a = propose(root, files, "dev", "factory: dev\nasks_per_day: 2\n", "/factory dev lower asks to 2", "a")
    b = propose(root, files, "dev", "factory: dev\nasks_per_day: 3\n", "/factory dev lower asks to 3", "b")
    for x in (a, b):
        validate(root, x["id"])
    drive(root, a["id"], factory="dev")
    code, err = run(root, "orchestrator", "change", "apply", b["id"])
    assert code == 3 and "changed since" in err["error"]["message"], err


def test_edited_change_is_refused(files):
    root = init_project(files)
    new_factory(root, files)
    out = propose(root, files, "dev", "factory: dev\nasks_per_day: 2\n", "/factory dev lower asks to 2", "e")
    validate(root, out["id"])
    path = root / out["path"]
    path.write_text(path.read_text().replace("asks_per_day: 2", "asks_per_day: 50"))
    code, err = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 3 and "edited" in err["error"]["message"]


def test_pause_and_resume(files):
    root = init_project(files)
    new_factory(root, files)
    req = write(files.parent / "pause.md", {"command": "/factory dev pause"})
    p = ok(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    assert p["class"] == "tighten"
    fields, _, _, _ = read_change(root, p["id"])
    assert fields["pause"]["factories"] == ["dev"] and "lead" in fields["pause"]["roles"]
    validate(root, p["id"])
    drive(root, p["id"], factory="dev")
    assert apply_mod.paused(root) == {"dev": p["id"]}
    code, _ = run(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    assert code == 3  # already paused
    req = write(files.parent / "resume.md", {"command": "/factory dev resume"})
    r = ok(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    assert r["class"] == "loosen"
    validate(root, r["id"])
    approve(root, r["id"], r["hash"], factory="dev")
    drive(root, r["id"], factory="dev")
    assert apply_mod.paused(root) == {}


def test_only_the_orchestrator_applies(files):
    root = init_project(files)
    new_factory(root, files)
    req = write(files.parent / "x.md", {"command": "/factory dev lower asks"},
                block("factories/dev/factory.yaml", "factory: dev\nasks_per_day: 2\n"))
    code, _ = run(root, "lead", "change", "propose", "--factory", "dev", "--from", req)
    assert code == 3


def test_type_copy_writes_nothing(files, tmp_path):
    root = init_project(files)
    tdir = make_type(tmp_path / "t")
    code, out = run(root, "orchestrator", "type", "copy", "dev", "--type", tdir)
    assert code == 2 and "type_source" in out["error"]["message"]  # not a git checkout here
    assert not (root / "factories" / "dev").exists()


def test_all_pause_is_one_project_change(files):
    root = init_project(files)
    new_factory(root, files)
    req = write(files.parent / "allpause.md", {"command": "/factory all pause"})
    p = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert p["class"] == "tighten" and p["path"].startswith("changes/")
    validate(root, p["id"])
    drive(root, p["id"])
    assert apply_mod.paused(root) == {"dev": p["id"]}
    assert any(s["role"] == "steward" for s in records.read_json(root / "status/schedules.json")["schedules"])


def test_project_setup_todos(files):
    root = init_project(files)
    todos = ok(root, "orchestrator", "setup", "todos")
    assert [t["topic"] for t in todos["todos"]] == ["setup:project:instructions"]
    assert todos["todos"][0]["request"]  # raised when init was applied


def _trigger_change(root, files, triggers, tag):
    text = records.dump_yaml({"factory": "dev", "triggers": triggers})
    return propose(root, files, "dev", text, f"/factory dev triggers {tag}", tag)


def test_switching_a_trigger_off_tightens_unless_it_is_an_alert(files):
    root = init_project(files)
    new_factory(root, files)
    sched = {"kind": "schedule", "cron": "CRON_TZ=Europe/Lisbon 0 6 * * *", "does": "tidy"}
    off = _trigger_change(root, files, [{"kind": "request"}, {**sched, "enabled": False}], "off")
    assert off["class"] == "tighten" and off["class_rule"] == "a trigger or other entry switched off"
    validate(root, off["id"])
    drive(root, off["id"], factory="dev")
    on = _trigger_change(root, files, [{"kind": "request"}, sched], "on")
    assert on["class"] == "loosen"  # switching it back on adds work
    alert = {"kind": "alert", "does": "triage"}
    with_alert = _trigger_change(root, files, [{"kind": "request"}, {**sched, "enabled": False}, alert], "alert")
    validate(root, with_alert["id"])
    approve(root, with_alert["id"], with_alert["hash"], factory="dev")
    drive(root, with_alert["id"], factory="dev")
    alert_off = _trigger_change(root, files, [{"kind": "request"}, {**sched, "enabled": False},
                                              {**alert, "enabled": False}], "alert-off")
    assert alert_off["class"] == "loosen"  # an alert is a safety check


def test_status_rebuild_keeps_a_paused_factory_off(files):
    root = init_project(files)
    new_factory(root, files)
    on = [s for s in records.read_json(root / "status/schedules.json")["schedules"] if s["factory"] == "dev"]
    assert on and all(s["on"] for s in on)
    req = write(files.parent / "pause2.md", {"command": "/factory dev pause"})
    p = ok(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    validate(root, p["id"])
    drive(root, p["id"], factory="dev")
    ok(root, "orchestrator", "status", "rebuild", "--only", "schedules")
    sched = records.read_json(root / "status/schedules.json")["schedules"]
    assert all(not s["on"] for s in sched if s["factory"] == "dev")
    assert all(s["on"] for s in sched if s["role"] == "steward")


def test_only_init_moves_a_file(files):
    root = init_project(files)
    new_factory(root, files)
    victim = files.parent / "victim.txt"
    victim.write_text("keep me\n")
    req = write(files.parent / "mv.md", {"command": "/factory dev lower asks", "moves": {"x.md": "../../victim.txt"}},
                block("factories/dev/factory.yaml", "factory: dev\nasks_per_day: 4\n"))
    code, _ = run(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    assert code == 2
    # A hand edit that adds moves after proposing breaks the hash, so it never applies either.
    out = propose(root, files, "dev", "factory: dev\nasks_per_day: 4\n", "/factory dev lower asks", "mv2")
    path = root / out["path"]
    path.write_text(path.read_text().replace("status: proposed", 'moves:\n  x.md: "../../victim.txt"\nstatus: proposed'))
    validate(root, out["id"])
    code, _ = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 3
    assert victim.read_text() == "keep me\n"


@pytest.mark.parametrize("edit", [("class: loosen", "class: tighten"), ("status: proposed", "status: applying")])
def test_class_and_status_in_the_file_are_not_trusted(files, edit):
    root = init_project(files)
    new_factory(root, files)
    out = propose(root, files, "dev", "factory: dev\nasks_per_day: 9\n", "/factory dev raise asks to 9", "cl")
    assert out["class"] == "loosen"
    if edit[0].startswith("class"):
        validate(root, out["id"])
    path = root / out["path"]
    path.write_text(path.read_text().replace(*edit))
    code, err = run(root, "orchestrator", "change", "apply", out["id"])
    assert code == 3, err  # no validator output, or no approval for a loosening
    assert "asks_per_day: 5" in (root / "factories/dev/factory.yaml").read_text()


def _steward_schedules(root):
    return [(s["when"], s["on"]) for s in records.read_json(root / "status/schedules.json")["schedules"]
            if s["role"] == "steward"]


def test_report_schedules_come_with_init_and_with_a_later_change(files):
    """Init creates the steward's report schedules; a project initialised without one gets it by a change."""
    root = init_project(files)
    assert _steward_schedules(root) == [("07:00", True), ("09:00", True)]  # daily run and daily report
    cfg = records.parse_yaml((root / "nightshift.yaml").read_text())
    cfg["weekly_review"] = "Mon 09:30"
    req = write(files.parent / "review.md", {"command": "set weekly_review", "short": "Add the weekly review"},
                block("nightshift.yaml", records.dump_yaml(cfg)))
    p = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert validate(root, p["id"])[0] == 0
    steps = [s["do"] for s in read_change(root, p["id"])[0]["steps"]]
    assert "schedules-off" in steps and "schedules-on" in steps
    assert p["class"] == "loosen"  # the owner approves it on its card
    approve(root, p["id"], p["hash"])
    drive(root, p["id"])
    assert _steward_schedules(root) == [("07:00", True), ("09:00", True), ("Mon 09:30", True)]
