"""beads T4, the store half of acceptance check 10: the core's commands on a store with a local database.

Every ``tasks`` command goes through the store ``services.task_store`` names; ``from-plan``, ``migrate`` and an
end are one batch with one save and one wait; the steward and the orchestrator confirm saves; the steward's
checks, the lead's status, the validator and the setup to-dos read the chosen store. The six guarantees a batch
keeps are tested one by one ("Guarantee 1" to "6"). Runs the real pinned ``bd`` and fails, never skips, without
it. The project is the made-up one of tests/apply (dev and content), built through the change path.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

TESTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TESTS / "apply"), str(TESTS / "validate")]

from apply_helpers import NOW, approve, drive, ok, run, validate  # noqa: E402
from end_support import CONTENT_TASK, DEV_TASKS, build, lead_number, propose_end  # noqa: E402
from nslib import CheckFailed, Refused, adapters, hashing, records, status, steward  # noqa: E402

HEAD = "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
AGENT_FILES = ("AGENTS.md", "CLAUDE.md", ".claude", ".codex", ".cursor", ".cursorrules", ".agents")
LATER = "2026-12-31T10:00:00Z"
PLAN = "pages"


def plan_file(tmp_path, rows: str, name="work-plan.md") -> Path:
    p = tmp_path / name
    p.write_text(f"# Work plan\n\n## Tasks\n\n{HEAD}{rows}")
    return p


ROWS = ("| T1 | Write the page | build | src/page/** | decision:D1 | page renders | S |\n"
        "| T2 | Check the page | review |  | T1 | reviewer passes | S |\n"
        "| T3 | Write the notes | doc | src/notes.md | T1 | notes match | S |\n")
IDS = [f"{PLAN}/v1/T{n}" for n in (1, 2, 3)]


# --------------------------------------------------------------------------
# The project and the store
# --------------------------------------------------------------------------

@pytest.fixture(scope="session")
def template(tmp_path_factory):
    """One database made by the adapter's real ``bd init`` steps; the tests copy it (3 s saved each time)."""
    if shutil.which("bd") is None:
        pytest.fail("the pinned bd must be on PATH for the task store tests", pytrace=False)
    base = tmp_path_factory.mktemp("bd-template")
    (base / "nightshift.yaml").write_text(
        "commit_author:\n  name: Example Owner\n  email: 1+example-owner@users.noreply.github.com\n")
    mod = adapters.load(adapters.find("task_store", "beads"))
    store = mod.BeadsStore(records.make_ctx(base, role="lead"), "dev", local=base / "local")
    store.local.mkdir()
    store._fresh_db()
    return store.local


@pytest.fixture
def quick(template, tmp_path, monkeypatch):
    """Short waits, this test's own local disks, and the template database."""
    monkeypatch.setenv("NS_TEST_TASK_STORE_WAIT_S", "0.05")
    monkeypatch.setenv("NS_TASK_STORE_LOCAL", str(tmp_path / "disks"))
    real = adapters.load

    def copy(store):
        for d in ("db", "home", "backup", "restore"):
            shutil.rmtree(store.local / d, ignore_errors=True)
        for d in ("db", "home"):
            shutil.copytree(template / d, store.local / d, symlinks=True)

    def load(folder):
        mod = real(folder)
        if Path(folder).name == "beads":
            mod.BeadsStore._fresh_db = copy
        return mod

    monkeypatch.setattr(adapters, "load", load)


def switch(root, confirm="second_session"):
    p = root / "nightshift.yaml"
    ns = records.parse_yaml(p.read_text())
    ns["services"]["task_store"] = {"adapter": "beads", "home": "project_files", "confirm": confirm}
    ns["commit_author"] = {"name": "Example Owner", "email": "1+example-owner@users.noreply.github.com"}
    p.write_text(records.dump_yaml(ns))


@pytest.fixture
def filed(tmp_path, quick):
    """The project on task files, with dev's two tasks and content's one."""
    root = build(tmp_path)
    p = root / "nightshift.yaml"
    ns = records.parse_yaml(p.read_text())
    ns["commit_author"] = {"name": "Example Owner", "email": "1+example-owner@users.noreply.github.com"}
    p.write_text(records.dump_yaml(ns))
    return root


@pytest.fixture
def root(tmp_path, filed):
    """The project on the new store, dev's one empty."""
    shutil.rmtree(filed / "factories" / "dev" / "tasks")
    switch(filed)
    ok(filed, "lead", "tasks", "start", "--factory", "dev", "--lead-number", 1)
    return filed


def raise_lead(root, role="lead"):
    n = lead_number(root, role)
    return ok(root, "orchestrator", "agents", "raise-lead", role, "--from", n)["lead_number"]


def folder(root, factory="dev") -> Path:
    return root / "factories" / factory / "task-store"


def files(root, factory="dev") -> dict:
    base = folder(root, factory)
    return {str(p.relative_to(base)): hashing.digest(p.read_bytes()) for p in base.rglob("*")
            if p.is_file() and not p.name.endswith(".part")}


def gens(root, factory="dev") -> list[str]:
    return sorted(p.parent.name for p in folder(root, factory).glob("gen/*/manifest.json"))


def journal(root, factory="dev") -> list[dict]:
    return sorted((json.loads(p.read_text()) for p in folder(root, factory).glob("journal/*.json")),
                  key=lambda e: (e["lead_number"], e["epoch"], e["seq"]))


def store(root, role="lead", factory="dev", disk=None, hooks=None, **waits):
    mod = adapters.load(adapters.find("task_store", "beads"))
    w = {"confirm": 0.05, "wait_15s": 0.05, "arrival": 0.01, "poll": 0.01, **waits}
    s = mod.BeadsStore(records.make_ctx(root, role=role, now=records.parse_time(NOW)), factory, local=disk,
                       waits=w, hooks=hooks)
    s.mod = mod
    return s


def from_plan(s, plan, version=1, n=1):
    return s.mod._load_beside("from_plan").run(s, str(plan), PLAN, version, n)


def listed(root, factory="dev", role="lead") -> dict:
    return {t["id"]: t for t in ok(root, role, "tasks", "list", "--factory", factory)["tasks"]}


class Stop(BaseException):
    """The lead dies here; nothing after it runs."""


def stop_at(point, nth):
    seen = []

    def fn(_):
        seen.append(1)
        if len(seen) == nth:
            raise Stop(point)
    return {point: fn}


# --------------------------------------------------------------------------
# Routing
# --------------------------------------------------------------------------

def test_every_task_command_goes_through_the_chosen_store(root, tmp_path):
    body = tmp_path / "t.json"
    a, b = "small/v1/T1", "small/v1/T2"
    for tid in (a, b):
        body.write_text(records.join_front_matter({"id": tid, "title": "Made up", "done_when": "it works"}, ""))
        made = ok(root, "lead", "tasks", "create", "--factory", "dev", "--lead-number", 1, "--from", body)
        assert made["confirmed"] is False and made["note"] == "saved, not confirmed"

    def write(*args):
        v = ok(root, "lead", "tasks", "get", args[1], "--factory", "dev")["task"]["version"]
        return ok(root, "lead", "tasks", *args, "--factory", "dev", "--lead-number", 1,
                  "--base", f"{v['generation']}:{v['seq']}")

    write("update", a, "--stage", "build")
    write("label", a, "--add", "urgent")
    write("link", a, "--waits-on", b)
    write("close", b, "--reason", "done")
    got = ok(root, "lead", "tasks", "get", a, "--factory", "dev")
    assert got["generation"] == gens(root)[-1] or got["generation"] in gens(root)
    assert (got["task"]["stage"], got["task"]["labels"], got["task"]["waits_on"]) == ("build", ["urgent"], [b])
    assert ok(root, "lead", "tasks", "list", "--factory", "dev", "--stage", "done")["tasks"][0]["id"] == b
    assert not (root / "factories" / "dev" / "tasks").exists()  # nothing went to task files


def test_a_repo_home_gets_a_pushed_copy_of_each_batch(root, tmp_path):
    """A local bare repo stands in for the private repo; no network."""
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@users.noreply.github.com",
                               *args], check=True, capture_output=True, text=True).stdout
    bare, seed = tmp_path / "app.git", tmp_path / "seed"
    git("init", "-q", "--bare", bare)
    git("init", "-q", seed)
    git("-C", seed, "commit", "-q", "--allow-empty", "-m", "seed")
    git("-C", seed, "push", "-q", bare, "HEAD:refs/heads/main")
    p = root / "nightshift.yaml"
    ns = records.parse_yaml(p.read_text())
    repo = ns["repos"][0]
    ns["services"]["task_store"]["home"] = repo
    ns["repo_settings"] = {**(ns.get("repo_settings") or {}), repo: {"address": str(bare), "visibility": "private"}}
    p.write_text(records.dump_yaml(ns))
    out = ok(root, "lead", "tasks", "from-plan", "--factory", "dev", "--lead-number", 1,
             "--plan", plan_file(tmp_path, ROWS), "--slug", PLAN, "--version", 1)
    assert out["created"] == IDS and out["pushed"] is True and "push_error" not in out
    assert "refs/dolt/data" in git("ls-remote", bare)
    assert out["generation"] in gens(root)  # and the save in project files, as ever


def test_task_files_stay_the_default_and_refuse_the_other_stores_commands(filed):
    assert set(listed(filed)) == set(DEV_TASKS)
    assert run(filed, "lead", "tasks", "start", "--factory", "dev", "--lead-number", 1)[0] == 9
    assert run(filed, "orchestrator", "tasks", "confirm", "--factory", "dev")[0] == 9
    assert run(filed, "orchestrator", "tasks", "migrate", "--to", "files", "--factory", "dev", "--dry-run")[0] == 9
    assert run(filed, "orchestrator", "tasks", "migrate", "--factory", "dev", "--dry-run")[0] == 2
    assert not folder(filed).exists()


def test_a_close_needs_a_base_and_an_end_close_takes_none(root):
    code, out = run(root, "lead", "tasks", "close", IDS[0], "--factory", "dev", "--lead-number", 1)
    assert code == 2 and "--base" in out["error"]["message"]
    code, _ = run(root, "orchestrator", "tasks", "close", IDS[0], "--factory", "dev", "--lead-number", 2,
                  "--end-change", "orchestrator-20261230T100000Z-aaaa")
    assert code == 2


def test_create_still_refuses_the_fields_only_a_carried_or_copied_task_brings(root):
    for field, value in (("waits_on", ["decision:D1"]), ("blocked", True), ("history", []), ("blocked_on", ["x"]),
                         ("stage_since", NOW)):
        with pytest.raises(Exception, match="create sets these itself"):
            store(root).create({"id": IDS[0], "title": "Made up", field: value}, 1)
    assert journal(root) == []


# --------------------------------------------------------------------------
# from-plan
# --------------------------------------------------------------------------

def test_from_plan_makes_every_row_with_one_save_and_one_wait(root, tmp_path):
    before = gens(root)
    out = ok(root, "lead", "tasks", "from-plan", "--factory", "dev", "--lead-number", 1,
             "--plan", plan_file(tmp_path, ROWS), "--slug", PLAN, "--version", 1)
    assert out["created"] == IDS and out["confirmed"] is False
    assert len(gens(root)) == len(before) + 1 and out["generation"] in gens(root)
    assert len(journal(root)) == 3
    one = ok(root, "lead", "tasks", "get", IDS[0], "--factory", "dev")["task"]
    assert one["waits_on"] == ["decision:D1"] and one["blocked"] is False
    # Again: nothing changes, nothing is saved, nothing waits.
    was = files(root)
    again = ok(root, "lead", "tasks", "from-plan", "--factory", "dev", "--lead-number", 1,
               "--plan", plan_file(tmp_path, ROWS), "--slug", PLAN, "--version", 1)
    assert again["unchanged"] is True and "generation" not in again and files(root) == was


def test_one_batch_waits_once(root, tmp_path):
    naps = []
    s = store(root)
    s.clock = SimpleNamespace(now=lambda: sum(naps), sleep=naps.append)
    s.confirm_mode = "wait_15s"
    from_plan(s, plan_file(tmp_path, ROWS))
    assert naps == [0.05]


def test_a_new_version_carries_pauses_and_supersedes(root, tmp_path):
    from_plan(store(root), plan_file(tmp_path, ROWS))
    s = store(root)
    v = s.get(IDS[0])["task"]["version"]
    s.update(IDS[0], 1, v, stage="build", blocked="decision:D2")
    s.close(IDS[1], 1, s.get(IDS[1])["task"]["version"], "done")
    rows = ("| T1 | Write the page | build | src/page/** | decision:D1 | page renders fast | S |\n"
            "| T2 | Check the page | review |  | T1 | reviewer passes | S |\n")
    out = from_plan(store(root), plan_file(tmp_path, rows), version=2)
    assert out["paused"] == [f"{PLAN}/v2/T1"] and out["carried"] == [f"{PLAN}/v2/T2"]
    assert out["superseded"] == [IDS[2]]
    paused = s.get(f"{PLAN}/v2/T1")
    assert paused["task"]["stage"] == "build" and paused["task"]["blocked"] is True
    assert paused["task"]["waits_on"] == ["decision:D1", "decision:D2", f"plan:{PLAN}/v2"]
    changes = [h["change"] for h in paused["history"]]
    assert changes[0] == "created" and changes[-1] == f"created from {IDS[0]}" and len(changes) == 3
    assert s.get(IDS[0])["task"]["closed_reason"] == "carried to v2"
    assert s.get(f"{PLAN}/v2/T2")["task"]["closed_reason"] == "done in v1"


def test_a_bad_table_is_refused_by_the_shared_rules_and_makes_nothing(root, tmp_path):
    bad = plan_file(tmp_path, "| T1 | Write the page | nosuch | src/** | T9 | renders | S |\n")
    code, out = run(root, "lead", "tasks", "from-plan", "--factory", "dev", "--lead-number", 1, "--plan", bad,
                    "--slug", PLAN, "--version", 1)
    assert code == 1 and len(out["findings"]) == 2
    assert journal(root) == [] and listed(root) == {}


# --------------------------------------------------------------------------
# The six guarantees of a batch
# --------------------------------------------------------------------------

def test_guarantee_1_each_write_is_a_closed_journal_file_before_the_next_starts(root, tmp_path):
    whole = []

    def look(_):
        whole.append([e["task"] for e in journal(root)])  # json.loads: each one reads whole
        assert not list(folder(root).glob("journal/*.part"))
    from_plan(store(root, hooks={"before_journal": look}), plan_file(tmp_path, ROWS))
    assert whole == [[], IDS[:1], IDS[:2]]


def test_guarantee_2_a_batch_the_store_moved_past_is_refused_and_keeps_its_entries(root, tmp_path):
    hits = []

    def another_start(_):
        hits.append(1)
        if len(hits) == 2:  # one write journaled: the same lead starts in another container
            store(root, disk=tmp_path / "other").start(1)
    before = files(root)
    with pytest.raises(Refused, match="the store moved on: restart to restore"):
        from_plan(store(root, hooks={"before_journal": another_start}), plan_file(tmp_path, ROWS))
    assert [e["task"] for e in journal(root)] == IDS
    assert before.items() <= files(root).items()
    # The other start re-applied the entry it saw; this restart lists the later ones, and drops none.
    out = store(root).start(1)
    assert [t["id"] for t in store(root).list()["tasks"]] == IDS[:1]
    assert [c["task"] for c in out["conflicts"]] == IDS[1:]


def test_guarantee_2_a_lead_replaced_before_the_save_saves_nothing(root, tmp_path):
    hits = []

    def replaced(_):
        hits.append(1)
        if len(hits) == 3:
            raise_lead(root)
    before = gens(root)
    with pytest.raises(Refused, match="handed over, not confirmed"):
        from_plan(store(root, hooks={"after_db": replaced}), plan_file(tmp_path, ROWS))
    assert gens(root) == before and [e["task"] for e in journal(root)] == IDS


def test_guarantee_3_no_write_counts_until_a_second_session_read_the_save_back(root, tmp_path):
    out = from_plan(store(root), plan_file(tmp_path, ROWS))
    assert out["confirmed"] is False and out["note"] == "saved, not confirmed"
    assert all(t["confirmed"] is False for t in listed(root).values())
    assert status.unconfirmed_writes(records.make_ctx(root, role="lead"), "dev") == 3

    def steward_reads(_):
        store(root, role="steward").confirm()
    s = store(root, hooks={"during_wait": steward_reads}, confirm=5)
    done = from_plan(s, plan_file(tmp_path, ROWS.replace("notes match", "notes match the page")), version=2)
    assert done["confirmed"] is True and done["confirmed_by"] == "steward"
    assert all("confirmed" not in t for t in listed(root).values())


STOPS = [("before_journal", 2, 1), ("journal_part", 2, 1), ("after_journal", 2, 2), ("after_lead_check", 3, 3),
         ("after_db", 2, 2), ("gen_part:backup.tgz", 1, 3), ("before_manifest", 1, 3), ("manifest_part", 1, 3),
         ("after_manifest", 1, 3), ("during_wait", 1, 3)]


@pytest.mark.parametrize("point,nth,journaled", STOPS)
@pytest.mark.parametrize("same_disk", [True, False], ids=["same-container", "new-container"])
def test_guarantee_4_a_stop_mid_batch_loses_nothing_and_shows_no_half(root, tmp_path, point, nth, journaled, same_disk):
    before = files(root)
    store(root, disk=tmp_path / "a").start(1)
    before.update(files(root))
    with pytest.raises(Stop):
        from_plan(store(root, disk=tmp_path / "a", hooks=stop_at(point, nth)), plan_file(tmp_path, ROWS))
    seen = sorted(t["id"] for t in store(root).list()["tasks"])
    assert seen == (IDS if point in ("after_manifest", "during_wait") else [])  # all of it or none of it
    s = store(root, disk=tmp_path / ("a" if same_disk else "b"))
    s.start(1)
    tasks = {t["id"] for t in s.list()["tasks"]}
    conflicts = {c["task"] for c in s.conflicts()}
    assert tasks | conflicts == set(IDS[:journaled]) and not tasks & conflicts
    out = from_plan(s, plan_file(tmp_path, ROWS))     # the lead runs it again: the rest, each once
    assert sorted(tasks | set(out["created"])) == IDS
    assert all(len(s.get(i)["history"]) == 1 for i in IDS)
    assert before.items() <= files(root).items()


def test_guarantee_5_no_file_is_changed_and_every_read_names_its_generation(root, tmp_path):
    seen: dict = {}

    def guard(_=None):
        now = files(root)
        assert seen.items() <= now.items()
        seen.update(now)
    guard()
    mod = store(root).mod
    s = store(root, hooks={p: guard for p in mod.HOOK_POINTS})
    out = from_plan(s, plan_file(tmp_path, ROWS))
    guard()
    assert store(root).list()["generation"] == out["generation"] == store(root).get(IDS[0])["generation"]


def test_guarantee_6_the_new_fields_survive_a_restore(root, tmp_path):
    from_plan(store(root), plan_file(tmp_path, ROWS))
    s = store(root)
    s.update(IDS[0], 1, s.get(IDS[0])["task"]["version"], blocked="decision:D2")
    from_plan(s, plan_file(tmp_path, ROWS.replace("page renders", "page renders fast")), version=2)
    was = {t["id"]: s.get(t["id"])["task"] for t in s.list()["tasks"]}
    fresh = store(root, disk=tmp_path / "fresh")
    fresh.start(1)
    assert fresh.db_tasks() == was
    t = was[f"{PLAN}/v2/T1"]
    assert t["blocked"] and t["blocked_on"] == ["decision:D2", f"plan:{PLAN}/v2"] and len(t["history"]) == 3
    assert json.loads(fresh.run_bd("show", fresh.mod.bd_id(IDS[2]), "--json"))[0]["status"] == "closed"


def test_guarantee_6_the_other_writers_need_a_raised_number(filed):
    code, out = run(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number", 1)
    assert code == 3 and "raised lead number" in out["error"]["message"] and files(filed) == {}


def test_a_batch_keeps_one_lead_number(root):
    s = store(root)
    with pytest.raises(Exception, match="one lead number|stale lead number"), s.batch(1):
        s.create({"id": IDS[0], "title": "Made up"}, 2)
    assert journal(root) == []


# --------------------------------------------------------------------------
# tasks migrate
# --------------------------------------------------------------------------

def test_migrate_dry_run_writes_nothing_and_the_real_run_copies_everything(filed, tmp_path):
    ok(filed, "lead", "tasks", "update", DEV_TASKS[0], "--factory", "dev", "--lead-number", 1, "--stage", "build",
       "--blocked", "decision:D1")
    ok(filed, "lead", "tasks", "link", DEV_TASKS[0], "--factory", "dev", "--lead-number", 1, "--waits-on", DEV_TASKS[1])
    ok(filed, "lead", "tasks", "close", DEV_TASKS[1], "--factory", "dev", "--lead-number", 1, "--reason", "done")
    source = {t: ok(filed, "lead", "tasks", "get", t, "--factory", "dev") for t in DEV_TASKS}
    task_files = {p.name: p.read_bytes() for p in (filed / "factories/dev/tasks").iterdir()}
    dry = ok(filed, "lead", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--dry-run")
    assert dry["tasks"] == 2 and dry["stages"] == {"build": 1, "done": 1}
    assert dry["to_copy"] == [DEV_TASKS[1], DEV_TASKS[0]] and not folder(filed).exists()  # a link's target first

    n = raise_lead(filed)
    assert run(filed, "lead", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number", n)[0] == 3
    out = ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number", n)
    assert sorted(out["copied"]) == sorted(DEV_TASKS) and out["confirmed"] is False
    assert len(gens(filed)) == 2 and all(g.startswith(f"L{n}-") for g in gens(filed))  # its start, then one save
    assert {p.name: p.read_bytes() for p in (filed / "factories/dev/tasks").iterdir()} == task_files
    # Safe to repeat.
    was = files(filed)
    assert ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number",
              n)["copied"] == [] and files(filed) == was

    switch(filed)
    for tid in DEV_TASKS:
        got = ok(filed, "lead", "tasks", "get", tid, "--factory", "dev")
        old = source[tid]
        for k in ("title", "stage", "stage_since", "blocked", "closed_reason", "done_when", "owner", "labels", "depends"):
            assert got["task"].get(k) == old["task"].get(k), k
        assert got["task"]["links"] == old["task"]["links"]
        assert got["history"][:-1] == old["history"] and got["history"][-1]["actor"] == "orchestrator"
        assert got["history"][-1]["change"] == "created from task file"
    # The lead starts on it and carries on.
    ok(filed, "lead", "tasks", "start", "--factory", "dev", "--lead-number", n)
    v = ok(filed, "lead", "tasks", "get", DEV_TASKS[0], "--factory", "dev")["task"]["version"]
    ok(filed, "lead", "tasks", "update", DEV_TASKS[0], "--factory", "dev", "--lead-number", n, "--stage", "review",
       "--base", f"{v['generation']}:{v['seq']}")
    code, out = run(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number", n)
    assert code == 3 and "aren't copies" in out["error"]["message"]


def test_migrate_refuses_a_file_it_cant_copy_and_a_factory_with_none(filed):
    (filed / "factories/dev/tasks/api__v1__T3.md").write_text("---\nid: api/v1/T3\nstage: nosuch\n---\n")
    code, out = run(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--dry-run")
    assert code == 1 and [x["file"] for x in out["findings"]] == ["api__v1__T3.md"]
    shutil.rmtree(filed / "factories/dev/tasks")
    assert run(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--dry-run")[0] == 4


def test_a_migrate_that_stopped_carries_on_under_the_next_raised_number(filed, tmp_path):
    def go(s, n):
        mod = s.mod
        return mod._load_beside("other_writers").migrate(s, mod._load_beside("from_plan").own_fields, n, False)
    n = raise_lead(filed)
    with pytest.raises(Stop):
        go(store(filed, role="orchestrator", disk=tmp_path / "a", hooks=stop_at("after_db", 1)), n)
    with pytest.raises(Refused):  # another container can't tell those files from another writer's
        go(store(filed, role="orchestrator", disk=tmp_path / "b"), n)
    n = raise_lead(filed)
    go(store(filed, role="orchestrator", disk=tmp_path / "b"), n)
    s = store(filed)
    assert sorted(t["id"] for t in s.list()["tasks"]) == sorted(DEV_TASKS) and s.conflicts() == []


# --------------------------------------------------------------------------
# Confirming, the lead's status, the steward's checks
# --------------------------------------------------------------------------

def _status(root, tmp_path, plans):
    body = tmp_path / "status.json"
    body.write_text(json.dumps({
        "state": "running", "reason": "made up", "current_task": None, "taken": [], "tasks": [], "last_runs": [],
        "goals": [], "pending_checks": [], "open_requests": [], "plans": plans, "unconfirmed_writes": 99}))
    ok(root, "lead", "status", "write", "--factory", "dev", "--lead-number", lead_number(root, "lead"), "--from", body)
    return json.loads((root / "factories/dev/status.json").read_text())


def test_the_status_counts_unconfirmed_writes_and_the_orchestrators_reads_confirm(root, tmp_path):
    from_plan(store(root), plan_file(tmp_path, ROWS))
    assert _status(root, tmp_path, [])["unconfirmed_writes"] == 3
    assert "confirm" not in ok(root, "lead", "tasks", "list", "--factory", "dev")  # never the writing lead
    out = ok(root, "orchestrator", "tasks", "list", "--factory", "dev")
    assert out["confirm"]["confirmed"] and all("confirmed" not in t for t in out["tasks"])
    assert "confirm" not in ok(root, "orchestrator", "tasks", "get", IDS[0], "--factory", "dev")  # nothing new
    assert _status(root, tmp_path, [])["unconfirmed_writes"] == 0


def test_the_status_of_a_task_files_factory_has_no_count(filed, tmp_path):
    assert "unconfirmed_writes" not in _status(filed, tmp_path, [])


def _check(root, name, now=LATER):
    code, out = run(root, "steward", "steward", "check", "--only", name, now=now)
    return code, out


def test_the_stewards_run_confirms_and_flags_what_stays_unconfirmed(root, tmp_path):
    from_plan(store(root), plan_file(tmp_path, ROWS))
    code, out = _check(root, "task-stores")
    assert code == 0 and "unconfirmed" in out["standing"][0]["what"]  # a check writes nothing
    assert not (folder(root) / "confirm").exists()
    with pytest.raises(Stop):  # a save whose manifest never came
        store(root, hooks=stop_at("before_manifest", 1)).create({"id": "late/v1/T1", "title": "Made up"}, 1)
    out = ok(root, "steward", "steward", "run", now=LATER)
    assert all("confirmed" not in t for t in listed(root).values())
    mine = [x for x in out["standing"] if x["check"] == "task-stores"]
    assert [m["what"].split(" of ")[0] for m in mine] == ["1 save(s)", "1 task write(s)"]  # and its journaled write
    assert all(m["new"] is True for m in mine)
    assert not [f for f in out["flags"] if f["check"] == "task-stores"]  # a health item files no request
    entry = next(c for c in records.read(root / out["report"])[0]["checks"] if c["check"] == "task-stores")
    assert "generation(s), the newest" in entry["detail"]


def test_a_conflict_and_a_newer_bad_save_are_the_orchestrators_and_a_known_one_is_health(root, tmp_path):
    def another(_):
        store(root, disk=tmp_path / "other").start(1)
    with pytest.raises(Refused):
        store(root, hooks={"before_journal": another}).create({"id": IDS[0], "title": "Made up"}, 1)
    out = ok(root, "steward", "steward", "run", now=LATER)
    (flag,) = [f for f in out["flags"] if f["check"] == "task-stores"]
    assert "in no save" in flag["what"] and IDS[0] in flag["evidence"] and flag["request"]
    out = ok(root, "steward", "steward", "run", now="2027-01-01T10:00:00Z")
    assert not [f for f in out["flags"] if f["check"] == "task-stores"]
    assert any("in no save" in x["what"] for x in out["standing"])
    newest = store(root).view()["generation"]
    (folder(root) / "gen" / newest / "tasks.jsonl").write_bytes(b"cut short")
    code, out = _check(root, "task-stores", now="2027-01-02T10:00:00Z")
    assert code == 1 and "don't check out" in out["flags"][0]["what"] and newest in out["flags"][0]["evidence"]


def test_the_single_writer_check_reads_the_stores_history(filed):
    n = raise_lead(filed)
    ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number", n)
    n2 = raise_lead(filed, "editor")
    ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "content", "--lead-number", n2)
    switch(filed)
    code, out = _check(filed, "task-actors")
    assert code == 0 and out["checks"][0]["detail"].startswith("3 task(s)"), out  # the raised number's writes are allowed
    at = "2026-12-30T10:00:00Z"
    lead = {"actor": "lead", "lead_number": 2, "at": at}
    allowed = steward._raised_writes({"a": [lead]})
    late = {"actor": "orchestrator", "at": "2026-12-30T11:00:00Z"}
    assert not allowed({**late, "lead_number": 2})   # under a number the lead already wrote under
    assert not allowed({**late, "lead_number": 1})   # never raised
    assert allowed({**late, "lead_number": 3})
    assert not allowed({**late, "actor": "coder", "lead_number": 3})


def test_someone_elses_write_is_flagged(root, tmp_path):
    p = root / "status" / "agents.json"
    data = json.loads(p.read_text())
    lead = next(a for a in data["agents"] if a["role"] == "lead")
    lead["role"] = "other-lead"
    p.write_text(json.dumps(data))
    store(root, role="other-lead").create({"id": IDS[0], "title": "Made up"}, 1)
    lead["role"] = "lead"
    p.write_text(json.dumps(data))
    code, out = _check(root, "task-actors")
    assert code == 1 and "changed by other-lead" in out["flags"][0]["what"]


def test_the_plans_store_check_compares_the_frozen_plan_with_the_store(root, tmp_path):
    frozen = root / "factories/dev/plans" / PLAN / "v1"
    frozen.mkdir(parents=True)
    plan = plan_file(frozen, ROWS)
    _status(root, tmp_path, [{"slug": PLAN, "version": 1, "status": "running"}])
    code, out = _check(root, "plans-store")
    assert code == 1 and "3 tasks of plan" in out["flags"][0]["what"]
    from_plan(store(root), plan)
    assert _check(root, "plans-store")[0] == 0
    store(root).create({"id": "stray/v1/T1", "title": "Made up"}, 1)
    code, out = _check(root, "plans-store")
    assert code == 1 and "stray/v1/T1" in out["flags"][0]["what"]


# --------------------------------------------------------------------------
# A factory's end, the validator, setup
# --------------------------------------------------------------------------

def test_an_end_closes_in_one_batch_under_a_raised_number_and_hands_linked_tasks_over(filed, tmp_path):
    ok(filed, "lead", "tasks", "create", "--factory", "dev", "--lead-number", 1, "--set", "id=api/v1/T3",
       "--set", "title=Made up", "--set", "done_when=works")
    for role, factory in (("lead", "dev"), ("editor", "content")):
        ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", factory,
           "--lead-number", raise_lead(filed, role))
    switch(filed)
    ok(filed, "lead", "tasks", "start", "--factory", "dev", "--lead-number", 2)
    assert ok(filed, "editor", "tasks", "get", CONTENT_TASK, "--factory", "content")["task"]["links"] == [
        {"factory": "dev", "task": DEV_TASKS[0], "relation": "waits-on"}]
    code, out = propose_end(filed, tmp_path)
    assert code == 0, out
    code, err = run(filed, "orchestrator", "tasks", "close", DEV_TASKS[1], "--factory", "dev", "--end-change", out["id"])
    assert code == 3 and "ledger" in err["error"]["message"]
    before, entries = len(gens(filed)), len(journal(filed))
    assert validate(filed, out["id"])[0] == 0
    approve(filed, out["id"], out["hash"], factory="dev")
    drive(filed, out["id"], factory="dev")
    (gone,) = (filed / "archive").glob("dev-*")
    made = sorted(p.parent.name for p in gone.glob("task-store/gen/*/manifest.json"))
    assert len(made) == before + 2 and sum(g.startswith("L3-") for g in made) == 2  # its restore, then one save
    new = [json.loads(p.read_text()) for p in gone.glob("task-store/journal/L3-*.json")]
    assert sorted(e["task"] for e in new) == [DEV_TASKS[1], "api/v1/T3"]
    assert {e["actor"] for e in new} == {"orchestrator"}
    assert len(list(gone.glob("task-store/journal/*.json"))) == entries + 2
    intake = [records.read(p)[0] for p in (filed / "factories/content/intake").glob("*.md")]
    assert [i.get("from_task") for i in intake if i.get("from_factory") == "dev"] == [DEV_TASKS[0]]


def test_the_validator_reads_the_chosen_store(filed):
    def provides():
        from nslib import validate as v
        p = v.Project(filed)
        v.rule_provides(p)
        return p.findings
    assert provides() == []
    n = raise_lead(filed, "editor")
    ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "content", "--lead-number", n)
    switch(filed)
    p = filed / "factories/content/tasks" / (CONTENT_TASK.replace("/", "__") + ".md")
    p.write_text(p.read_text().replace("dev:", "nosuch:"))
    assert provides() == []  # the old task file isn't read any more
    s = store(filed, role="editor", factory="content")
    s.create({"id": "posts/v1/T2", "title": "Made up", "depends": ["dev:nosuch"]}, n)
    (found,) = provides()
    assert "posts/v1/T2" in str(found) and "doesn't provide 'nosuch'" in str(found).replace("\\", "")


def test_the_setup_to_do_names_the_pinned_version_once(filed):
    def todos(factory):
        return [t for t in ok(filed, "orchestrator", "setup", "todos", "--factory", factory)["todos"]
                if "task-store" in t["topic"]]
    assert todos("dev") == []
    switch(filed)
    (one,), (same,) = todos("dev"), todos("content")
    assert one["topic"] == same["topic"]  # project-wide: raised once
    mod = adapters.load(adapters.find("task_store", "beads"))
    assert f"@{mod.BD_VERSION}" in one["text"] and "setup script" in one["text"]


def test_a_real_init_and_the_core_commands_write_no_agent_files(filed, tmp_path, monkeypatch):
    monkeypatch.undo()  # the real bd init steps
    monkeypatch.setenv("NS_TEST_TASK_STORE_WAIT_S", "0.05")
    monkeypatch.setenv("NS_TASK_STORE_LOCAL", str(tmp_path / "disks"))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    n = raise_lead(filed)
    ok(filed, "orchestrator", "tasks", "migrate", "--to", "beads", "--factory", "dev", "--lead-number", n)
    switch(filed)
    ok(filed, "lead", "tasks", "start", "--factory", "dev", "--lead-number", n)
    found = [p for base in (tmp_path / "disks", folder(filed), work) for p in base.rglob("*") if p.name in AGENT_FILES]
    assert found == [] and list(work.iterdir()) == []
