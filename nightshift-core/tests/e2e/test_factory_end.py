"""S3 end to end: ending a temporary factory and removing nightshift, from the packaged skill
(plan factory-end, acceptance checks 4, 5, 6 and 9).

From the unpacked zip, on a scratch project set up with ``/factory init`` (test_scenario.py):

1. A temporary development factory whose ``ends_when`` date has passed. Its lead runs
   ``factory end-check`` (met) and keeps a run record. The orchestrator proposes the end: the proposal
   runs end-check itself, so the class is tighten and no card is needed. Applying it stops halfway
   (the archive move fails), and ``change resume`` on the next wake finishes it. The factory is then
   under ``archive/<name>-<date>/`` with its run record and final-report.md; no schedule is on, no
   tool grant is left, its requests are withdrawn in the ledger and its lead is ended.
2. ``/factory remove`` over two factories: it waits for the owner's approval, then leaves nothing
   scheduled, both factories archived and the steward ended.

Each step's writer role is checked, and the ledger kinds come in order. Everything runs in a
temporary folder, never against a live nightshift folder.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from e2e_support import SOURCE, Project, block, build_and_unpack, fm
from nslib import records
from test_scenario import FACTORY, init

LEAD = "dev-lead"
DAY = "2026-12-30"
TEMPORARY = FACTORY + "lifetime: temporary\nends_when:\n  date: \"2026-12-29\"\n"
WEB = (FACTORY.replace("factory: dev", "factory: web").replace("dev-lead", "web-lead")
       .replace("nightshift-core/**", "web/**"))


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def p(tmp_path, skill):
    return Project(tmp_path, skill)


def web_type(p: Project) -> Path:
    """A second made-up type from the development one: its own role names and intake kinds,
    so two factories can live side by side."""
    tdir = p.tmp / "types" / "webwork"
    shutil.copytree(p.skill / "types" / "development", tdir)
    text = (tdir / "type.yaml").read_text()
    for old, new in (("type: development\n", "type: webwork\n"), ("  dev-lead:\n", "  web-lead:\n"),
                     ("  coder:\n", "  web-coder:\n"), ("  code-reviewer:\n", "  web-reviewer:\n"),
                     ("kind: change-request", "kind: site-request"), ("kind: bug-report", "kind: site-bug")):
        assert old in text
        text = text.replace(old, new)
    (tdir / "type.yaml").write_text(text)
    return tdir


def add_factory(p: Project, name: str, text: str, lead: str, tdir: Path | None = None) -> dict:
    tdir = tdir or p.skill / "types" / "development"
    extra = {"type_source": SOURCE} if tdir.name != "development" else {}
    out = p.ok("orchestrator", "change", "propose", "--factory", name,
               body=fm({"command": f"/factory new {tdir.name}", "short": f"New {name} factory",
                        "type_from": str(tdir), **extra}, block(f"factories/{name}/factory.yaml", text)))
    p.validate(out["id"])
    p.approve_change(out)
    p.drive(out["id"], {lead: (name, "lead")})
    return out


def grants(p: Project, factory: str) -> list[str]:
    """The tool grants status/tools.json lists for a factory (``<factory>:<tool>``)."""
    return [u for t in p.json("status/tools.json")["tools"] for u in t.get("used_by") or []
            if u.startswith(f"{factory}:")]


def kinds_since(p: Project, before: int) -> list[str]:
    """The ledger kinds written since, each by the orchestrator."""
    events = p.events()[before:]
    assert {e["role"] for e in events} == {"orchestrator"}
    return [e["kind"] for e in events]


def files_under(path: Path) -> list[str]:
    return sorted(q.relative_to(path).as_posix() for q in path.rglob("*") if q.is_file())


def test_a_temporary_factory_past_its_date_ends_at_once(p):
    init(p)
    add_factory(p, "dev", TEMPORARY, LEAD)
    root = p.root
    assert any(s["factory"] == "dev" and s["on"] for s in p.json("status/schedules.json")["schedules"])
    assert grants(p, "dev")
    open_requests = [r for r in (root / "requests").glob("*.md")]
    assert open_requests  # the setup to-dos the new factory raised

    # The lead's run: end-check says met; it keeps a run record and reports done, citing the result.
    check = p.ok(LEAD, "factory", "end-check", "dev")
    assert (check["temporary"], check["met"], check["ends_when"]) == (True, True, "date")
    run = p.ok(LEAD, "record", "write", "run-record", "--factory", "dev", "--lead-number", "1", body=fm({
        "factory": "dev", "policy_hash": p.ok("orchestrator", "policy", "render", "--factory", "dev")["policy_hash"],
        "trigger": "schedule:dev:dev-lead", "timeline": [], "decisions": [], "ledger_events": [], "lessons": [],
        "result": "done"}))
    assert run["path"].startswith("factories/dev/")

    # The orchestrator proposes the end; the proposal's own end-check makes it a tightening.
    before = len(p.events())
    end = p.ok("orchestrator", "change", "propose", "--factory", "dev",
               body=fm({"command": "/factory dev end", "short": "End dev"}))
    assert end["class"] == "tighten" and end["path"] == f"changes/{end['id']}.md"
    code, _ = p.run(LEAD, "change", "apply", end["id"])
    assert code == 3  # only the orchestrator applies
    p.validate(end["id"])

    # A stop halfway: the archive move fails (something sits where archive/ should be).
    (root / "archive").write_text("in the way\n")
    args, did = ["change", "apply", end["id"]], []
    for _ in range(10):
        code, out = p.run("orchestrator", *args)
        if code != 0:
            break
        did.append(out["waiting_on"]["step"])  # an orchestrator step: it does it, then confirms
        args = ["change", "apply", end["id"], "--did", did[-1]]
    assert code != 0 and did == ["schedules-off", "tools"]
    steps = {s_["do"]: s_.get("done_at") for s_ in records.read(root / end["path"])[0]["steps"]}
    assert steps["report"] and not steps["archive"] and not steps["active"]
    assert (root / "factories" / "dev").is_dir()  # not archived yet
    assert any(s["factory"] == "dev" for s in p.json("status/schedules.json")["schedules"])

    # The next wake: change resume finishes it from the last recorded step.
    (root / "archive").unlink()
    resumed = p.ok("orchestrator", "change", "resume")
    assert end["id"] in resumed["resumed"], resumed

    archived = root / "archive" / f"dev-{DAY}"
    assert archived.is_dir() and not (root / "factories" / "dev").exists()
    kept = files_under(archived)
    assert "final-report.md" in kept and Path(run["path"]).relative_to("factories/dev").as_posix() in kept
    assert end["id"] in (archived / "final-report.md").read_text()
    assert not [s for s in p.json("status/schedules.json")["schedules"] if s.get("on") and s.get("factory") == "dev"]
    assert grants(p, "dev") == []
    # Its open requests are withdrawn in the ledger, each citing the change's hash.
    listed = [r["request"] for r in records.read(root / end["path"])[0]["end"]["requests"]]
    assert listed and set(listed) <= {r.stem for r in open_requests}
    withdrawn = [records.read(root / e["path"])[0] for e in p.events("withdrawn")]
    assert sorted(w["request"] for w in withdrawn) == sorted(listed)
    assert all(w["hash"] == end["hash"] and w["role"] == "orchestrator" for w in withdrawn)
    lead = next(a for a in p.json("status/agents.json")["agents"] if a["role"] == LEAD)
    assert lead["state"] == "archived"
    assert p.run("orchestrator", "factory", "end-check", "dev")[0] == 4  # no factory dev any more
    # Ledger kinds, in order: the change copy, then a withdrawn per open request. No approval: a tightening.
    kinds = kinds_since(p, before)
    assert kinds == ["change"] + ["withdrawn"] * len(listed)
    assert p.ok("orchestrator", "config", "check-hash", "--all")["matches"] is True


def test_remove_over_two_factories_waits_for_the_owner_then_switches_everything_off(p):
    init(p)
    add_factory(p, "dev", FACTORY, LEAD)
    add_factory(p, "web", WEB, "web-lead", web_type(p))
    root = p.root
    assert any(s["role"] == "steward" and s["on"] for s in p.json("status/schedules.json")["schedules"])

    before = len(p.events())
    rm = p.ok("orchestrator", "change", "propose", "--project", body=fm({"command": "/factory remove",
                                                                         "short": "Remove nightshift"}))
    assert rm["class"] == "loosen"
    p.validate(rm["id"])
    code, err = p.run("orchestrator", "change", "apply", rm["id"])
    assert code == 3 and "approval" in err["error"]["message"]  # always the owner's card
    p.approve_change(rm)
    p.drive(rm["id"], {})

    assert [s for s in p.json("status/schedules.json")["schedules"] if s.get("on")] == []
    for name in ("dev", "web"):
        assert (root / "archive" / f"{name}-{DAY}" / "final-report.md").is_file()
        assert not (root / "factories" / name).exists()
    agents = {a["role"]: a for a in p.json("status/agents.json")["agents"]}
    assert all(agents[r]["state"] == "archived" for r in ("steward", LEAD, "web-lead"))
    assert agents["orchestrator"]["state"] != "archived"
    # A rebuild later keeps every schedule off; nightshift/ and its ledger stay as the record.
    p.ok("orchestrator", "status", "rebuild")
    assert [s for s in p.json("status/schedules.json")["schedules"] if s.get("on")] == []
    assert (root / "nightshift.yaml").is_file()
    # Ledger kinds: the approval request's number, the owner's approval, the change copy, the withdrawals.
    kinds = kinds_since(p, before)
    asked = [r for e in records.read(root / rm["path"])[0]["remove"]["ends"] for r in e["requests"]]
    assert kinds == ["asked", "approval", "change"] + ["withdrawn"] * len(asked) and asked
    # The setup to-dos to undo outside are raised, one per step the remove listed.
    topics = [records.read(r)[0].get("topic") or "" for r in (root / "requests").glob("*.md")]
    undo = [t for t in topics if t.startswith("remove:")]
    listed_todos = {t["topic"] for t in records.read(root / rm["path"])[0]["remove"]["todos"]}
    assert undo and sorted(undo) == sorted(f"remove:{t}" for t in listed_todos)
