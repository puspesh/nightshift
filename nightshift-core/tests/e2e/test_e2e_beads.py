"""beads end to end: a lead dies before its save and a replacement lead carries on, from the packaged skill
(beads, acceptance check 10).

The project is set up with ``/factory init`` from the unpacked zip (test_scenario.py) and moved to the beads
store, home ``project_files``, by a project change. The real pinned ``bd`` runs; the test fails, never skips,
without it. Each container is its own local disk (``NS_TASK_STORE_LOCAL``), and every step is a separate run
of the packaged ns.py. A lead that dies is the same packaged ns.py run by a small driver that ends the process
with ``os._exit`` at one of the store's hook points, so nothing after that point runs: no ``finally``, no
cleanup. Waits are shortened with ``NS_TEST_TASK_STORE_WAIT_S``. Every value is made up.

1. The lead writes; the orchestrator reads the view. The lead dies after a write reached its journal and the
   database but before its save. The orchestrator raises the lead number; a replacement lead in a new
   container restores and carries on. Every write that reported success is there; the dead lead's number is
   refused; no file in the store's folder is ever changed; every read names its generation. The dead lead's
   write stays in its journal and is never lost or applied twice, in both ways the design allows (write step
   5 and Restore): if its entry is in the folder when the replacement restores, it is on the restored line
   and is replayed once, and the dead lead's change repeated from what it read is refused; if the entry
   arrives only after the replacement's first save (the test holds the file outside the folder until then),
   it is off the new line, so it is listed as a conflict and never applied.
2. A ``tasks from-plan`` batch stops after two of its three writes; the lead starts again and runs it again,
   which ends with all three tasks, each once (roles/lead.md).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from e2e_support import Project, block, build_and_unpack, fm
from test_scenario import LEAD, init, new_factory

AGENT_FILES = ("AGENTS.md", "CLAUDE.md", ".claude", ".codex", ".cursor", ".cursorrules", ".agents")
STORE = "  task_store:\n    adapter: beads\n    home: project_files\n    confirm: second_session\n"
SLUG = "pages"
WORK_PLAN = """# Work plan: pages (v1)

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Write the page | build | nightshift-core/pages/** | | the page renders | S |
| T2 | Check the page | review | | T1 | the reviewer passes it | S |
| T3 | Write the notes | doc | nightshift-core/notes.md | T1 | the notes match | S |
"""
IDS = [f"{SLUG}/v1/T{n}" for n in (1, 2, 3)]

# The dying lead: the packaged ns.py, ended at the NTH pass through hook POINT. Loaded from the unpacked skill.
DRIVER = '''import os, sys
scripts, point, nth = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, scripts)
import ns
from nslib import adapters
real, seen = adapters.load, []
def load(folder):
    mod = real(folder)
    cls = getattr(mod, "BeadsStore", None)
    if cls is not None and not getattr(cls, "_dies_here", False):
        hook = cls._hook
        def dying(self, at):
            if at == point:
                seen.append(at)
                if len(seen) == nth:
                    sys.stdout.flush()
                    os._exit(137)
            return hook(self, at)
        cls._hook, cls._dies_here = dying, True
    return mod
adapters.load = load
sys.exit(ns.main(sys.argv[4:]))
'''


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    if shutil.which("bd") is None:
        pytest.fail("the pinned bd must be on PATH for the beads end-to-end test", pytrace=False)
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


class Store(Project):
    """The project on the beads store; ``disk`` names the container a step runs in."""

    def __init__(self, tmp, skill):
        super().__init__(tmp, skill)
        self.env["NS_TEST_TASK_STORE_WAIT_S"] = "0.05"
        self.driver = tmp / "dying.py"
        self.driver.write_text(DRIVER)
        self.seen: dict = {}   # every store file seen so far, by its digest: none may change

    def on(self, disk: str) -> "Store":
        self.env["NS_TASK_STORE_LOCAL"] = str(self.tmp / "disks" / disk)
        return self

    def folder(self) -> Path:
        return self.root / "factories" / "dev" / "task-store"

    def look(self) -> dict:
        """Every finished file in the store's folder; none seen before may have changed."""
        now = {str(f.relative_to(self.folder())): hashlib.sha256(f.read_bytes()).hexdigest()
               for f in self.folder().rglob("*") if f.is_file() and not f.name.endswith(".part")}
        assert self.seen.items() <= now.items(), "a file in the store's folder changed"
        self.seen.update(now)
        return now

    def tasks(self, role: str, *args) -> dict:
        out = self.ok(role, "tasks", *args, "--factory", "dev")
        self.look()
        return out

    def dies(self, point: str, nth: int, role: str, *args, hold: bool = False) -> None:
        """Run the packaged ns.py and end its process at the nth pass through ``point``. With ``hold``, the
        journal entry it left is kept out of the folder until ``release``: a file that arrives late."""
        before = set(self.folder().glob("journal/*.json"))
        argv = [sys.executable, "-I", str(self.driver), str(self.skill / "scripts"), point, str(nth),
                "--root", str(self.root), "--role", role, "--now", self.now(), "tasks", *map(str, args)]
        out = subprocess.run(argv, cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=120)
        assert out.returncode == 137 and not out.stdout.strip(), (out.returncode, out.stdout, out.stderr)
        if hold:
            (entry,) = set(self.folder().glob("journal/*.json")) - before
            self.held = (entry, self.tmp / "in-transit" / entry.name)
            self.held[1].parent.mkdir()
            entry.rename(self.held[1])
        self.look()

    def release(self) -> None:
        entry, away = self.held
        away.rename(entry)
        self.look()

    def journal(self) -> list[dict]:
        return sorted((json.loads(f.read_text()) for f in self.folder().glob("journal/*.json")),
                      key=lambda e: (e["lead_number"], e["epoch"], e["seq"]))

    def gens(self) -> list[str]:
        return sorted(f.parent.name for f in self.folder().glob("gen/*/manifest.json"))


@pytest.fixture
def p(tmp_path, skill):
    p = Store(tmp_path, skill)
    init(p)
    new_factory(p)
    text = (p.root / "nightshift.yaml").read_text()
    assert "  task_store: files\n" in text
    out = p.ok("orchestrator", "change", "propose", "--project",
               body=fm({"command": "/factory config task_store beads", "short": "Keep tasks in the beads store"},
                       block("nightshift.yaml", text.replace("  task_store: files\n", STORE))))
    p.validate(out["id"])
    p.approve_change(out)
    assert p.drive(out["id"], {})["applied"]
    started = p.on("lead-a").tasks(LEAD, "start", "--lead-number", 1)
    assert started["restored"] is None and started["generation"].startswith("L1-")
    return p


def task_body(tid: str) -> str:
    return fm({"id": tid, "title": f"Made-up task {tid}", "kind": "task", "depends": []})


def version(got: dict) -> str:
    v = got["task"]["version"]
    return f"{v['generation']}:{v['seq']}"


def lead_number(p: Project) -> int:
    return next(a for a in p.json("status/agents.json")["agents"] if a["role"] == LEAD)["lead_number"]


# --------------------------------------------------------------------------
# 1. A lead dies before its save; a replacement lead carries on


@pytest.mark.parametrize("arrives", ["before-the-restore", "after-the-first-save"])
def test_a_lead_dies_before_its_save_and_a_replacement_lead_carries_on(p, arrives):
    t1, t2, t3 = (f"notes/v1/T{n}" for n in (1, 2, 3))
    # The lead writes twice; each write reports its generation, and the orchestrator's reads name the same.
    made = {}
    for tid in (t1, t2):
        out = p.on("lead-a").ok(LEAD, "tasks", "create", "--factory", "dev", "--lead-number", 1, body=task_body(tid))
        made[tid] = out["generation"]
        p.look()
    view = p.on("orchestrator").tasks("orchestrator", "list")
    assert sorted(t["id"] for t in view["tasks"]) == [t1, t2] and view["generation"] == made[t2]
    assert view["confirm"]["confirmed"]  # the orchestrator's read is the second session that confirms
    saved = p.gens()

    # The lead moves T1 to build and dies once the write is in its journal and its database, before the save.
    read = p.tasks("orchestrator", "get", t1)
    assert read["generation"] == made[t2]
    p.on("lead-a").dies("after_db", 1, LEAD, "update", t1, "--factory", "dev", "--lead-number", 1,
                        "--base", version(read), "--stage", "build", hold=arrives == "after-the-first-save")
    assert p.gens() == saved  # nothing saved

    # The orchestrator still reads the last save, and names it.
    view = p.on("orchestrator").tasks("orchestrator", "list")
    assert view["generation"] == made[t2]
    assert {t["id"]: t["stage"] for t in view["tasks"]}[t1] == read["task"]["stage"]

    # The orchestrator raises the lead number; a replacement lead in a new container restores.
    n = p.ok("orchestrator", "agents", "raise-lead", LEAD, "--from", 1)["lead_number"]
    assert n == 2 == lead_number(p)
    started = p.on("lead-b").tasks(LEAD, "start", "--lead-number", n)
    assert started["restored"] == made[t2] and started["generation"].startswith(f"L{n}-")
    assert started["conflicts"] == []
    if arrives == "before-the-restore":
        # A complete entry on the restored line is replayed once (design, Restore and write step 5).
        assert started["replayed"]["seq"] == p.journal()[-1]["seq"]
    else:
        assert started["replayed"] is None
        p.release()  # the dead lead's entry arrives only now, after the replacement's first save

    # The dead lead's number is refused from now on; the replacement carries on.
    code, out = p.on("lead-a").run(LEAD, "tasks", "create", "--factory", "dev", "--lead-number", 1,
                                   body=task_body("notes/v1/T9"))
    assert code == 3, out
    out = p.on("lead-b").ok(LEAD, "tasks", "create", "--factory", "dev", "--lead-number", n, body=task_body(t3))
    p.look()
    lost = [e for e in p.journal() if e["lead_number"] == 1 and e["base"] is not None]
    assert len(lost) == 1  # the dead lead's write stays in its journal, as it was written
    if arrives == "after-the-first-save":
        assert [c["task"] for c in out["conflicts"]] == [t1]  # off the new line: listed, never applied
    got = p.tasks(LEAD, "get", t1)
    replayed = arrives == "before-the-restore"
    assert got["task"]["stage"] == ("build" if replayed else read["task"]["stage"])
    assert len(got["history"]) == (2 if replayed else 1)
    # Repeating the dead lead's change from what it read is refused once it was replayed: never applied twice.
    code, out = p.run(LEAD, "tasks", "update", t1, "--factory", "dev", "--lead-number", n, "--base", version(read),
                      "--stage", "build")
    assert (code, "changed since you read it" in str(out)) == ((3, True) if replayed else (0, False)), out
    p.look()

    # The orchestrator reads the new view: every write that reported success, T1's change once.
    view = p.on("orchestrator").tasks("orchestrator", "list")
    last = p.tasks("orchestrator", "get", t3)["generation"]
    assert view["generation"] == last and sorted(t["id"] for t in view["tasks"]) == [t1, t2, t3]
    got = p.tasks("orchestrator", "get", t1)
    assert got["generation"] == last and got["task"]["stage"] == "build" and len(got["history"]) == 2
    conflicts = [c["task"] for c in p.tasks("orchestrator", "conflicts")["conflicts"]]
    assert conflicts == ([] if replayed else [t1])
    assert lost[0] in p.journal()

    # Generic: no agent files anywhere, and no address of any kind in the store's folder or nightshift.yaml.
    assert not [f for f in p.tmp.rglob("*") if f.name in AGENT_FILES]
    for f in [*p.folder().rglob("*.json"), *p.folder().rglob("*.jsonl"), p.root / "nightshift.yaml"]:
        assert "://" not in f.read_text(errors="replace"), f


# --------------------------------------------------------------------------
# 2. A batch stopped after two of three writes, then a restart and a rerun


def test_a_batch_stopped_after_two_writes_ends_with_all_three_once_when_run_again(p):
    plan = p.tmp / "work-plan.md"
    plan.write_text(WORK_PLAN)
    batch = ("from-plan", "--factory", "dev", "--plan", plan, "--slug", SLUG, "--version", 1, "--lead-number", 1)
    p.on("lead-a").dies("before_journal", 3, LEAD, *batch)  # two writes reached the journal, the third didn't
    assert [e["task"] for e in p.journal()] == IDS[:2]
    assert p.on("orchestrator").tasks("orchestrator", "list")["tasks"] == []  # no half batch shows

    # The lead's next start, in a new container, applies what reached the journal; the rerun adds the rest.
    started = p.on("lead-a2").tasks(LEAD, "start", "--lead-number", 1)
    assert started["conflicts"] == []
    out = p.ok(LEAD, "tasks", *batch)
    p.look()
    assert out["created"] == IDS[2:]
    view = p.on("orchestrator").tasks("orchestrator", "list")
    assert sorted(t["id"] for t in view["tasks"]) == IDS and view["generation"] == out["generation"]
    for tid in IDS:
        assert len(p.tasks("orchestrator", "get", tid)["history"]) == 1
    assert sorted(e["task"] for e in p.journal()) == IDS  # each written once
