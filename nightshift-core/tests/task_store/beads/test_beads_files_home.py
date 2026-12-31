"""beads T2, checks 2 and 8, the setup and the confirm path, with home project_files and the real pinned bd.

- Check 2: every operation works; a fresh copy restores ids, stages, labels, dependencies, comments, close reasons
  and history for saved generations; the restored database is checked against its manifest; tasks.jsonl serves
  list and get with no bd.
- Setup: bd 1.5.1 is pinned in adapter.yaml and checked; ``bd init --stealth`` outside every repo, metrics off, no
  remotes, the git email the project's commit_author noreply address; no agent files are written.
- Check 8: the orchestrator writes only under a raised lead number in a new epoch; two calls in one container are
  serialized by the local lock.
- Confirming (docs/adapters.md, "Confirming a write"): second_session returns success once the orchestrator or the
  steward has read the generation back, else "saved, not confirmed" after 2 minutes; wait_15s waits 15 seconds.
  The shipped waits are 2 minutes and 15 seconds; tests shorten them only through their own setting.

Everything here is made up.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from nslib import CheckFailed, Refused, UsageError, records

T1, T2, T3 = "acme-plan/v1/T1", "acme-plan/v1/T2", "acme-plan/v1/T3"
CORE = Path(__file__).resolve().parents[3]


def bd_json(store, *args):
    return json.loads(store.run_bd(*args, "--json"))


def native(store, task_id, bx):
    """What Beads itself holds for a task: status, labels, dependencies, comments, close reason, history."""
    iid = bx.A.bd_id(task_id)
    row = next(r for r in (json.loads(x) for x in store.export().decode().splitlines()) if r["id"] == iid)
    return {"status": row["status"], "labels": sorted(row.get("labels") or []),
            "deps": sorted(d["depends_on_id"] for d in row.get("dependencies") or []),
            "comments": [c["text"] for c in bd_json(store, "comments", iid)],
            "close_reason": row.get("close_reason"), "owner": row.get("owner"),
            "history": len(bd_json(store, "history", iid))}


# --------------------------------------------------------------------------
# The pinned version and the setup
# --------------------------------------------------------------------------

def test_beads_is_pinned_to_1_5_1_and_checked(disk, bx, tmp_path):
    assert bx.A.BD_VERSION == "1.5.1"
    manifest = (CORE / "adapters" / "task_store" / "beads" / "adapter.yaml").read_text()
    assert "@beads/bd@1.5.1" in manifest and "1.5.1" in records.parse_yaml(manifest)["limits"][0]
    store = disk.store()
    store.local.mkdir(parents=True)
    assert store.check_version().startswith("bd version 1.5.1 ")
    other = tmp_path / "bin" / "bd"
    other.parent.mkdir()
    other.write_text("#!/bin/sh\necho 'bd version 1.6.0 (example)'\n")
    other.chmod(0o755)
    with pytest.raises(CheckFailed, match="pinned 1.5.1"):
        disk.store().__class__(store.ctx, bx.FACTORY, local=store.local, folder=store.fs, bd=str(other)).check_version()


def test_the_database_is_stealth_outside_every_repo_with_metrics_off_and_no_remotes(disk, bx, real_init):
    store = disk.store()
    store.start(1)
    db = store.db
    assert not str(db.resolve()).startswith(str(disk.root.resolve()))        # never in project files
    git = lambda *a: subprocess.run(["git", *a], cwd=db, capture_output=True, text=True, env=store._env()).stdout
    assert git("remote").split() == []
    assert git("config", "user.email").strip() == bx.NOREPLY
    assert ".beads" in (db / ".git" / "info" / "exclude").read_text()
    assert "OFF" in store.run_bd("metrics")
    agent_files = [p for p in list(db.rglob("*")) + list(disk.root.rglob("*"))
                   if p.name in ("AGENTS.md", "CLAUDE.md", ".cursorrules") or ".claude" in p.parts]
    assert agent_files == []
    store.create({"id": T1, "title": "Build the first part"}, 1)
    assert native(store, T1, bx)["owner"] == bx.NOREPLY                       # owner comes from the git email


def test_a_commit_author_without_a_noreply_address_is_refused(disk, real_init):
    (disk.root / "nightshift.yaml").write_text("commit_author:\n  name: Example Owner\n  email: owner@example.com\n")
    with pytest.raises(UsageError, match="noreply"):
        disk.store().start(1)


# --------------------------------------------------------------------------
# Check 2: every operation, and a fresh copy restores everything
# --------------------------------------------------------------------------

def test_every_operation_works_and_a_fresh_copy_restores_everything(disk, bx, monkeypatch, real_init):
    lead = disk.store()
    a = lead.create({"id": T1, "title": "Build the first part", "labels": ["api"], "size": "m"}, 1)
    b = lead.create({"id": T2, "title": "Build the second part"}, 1)
    c = lead.create({"id": T3, "title": "Carried from an earlier version", "stage": "done",
                     "closed_reason": "carried to v2"}, 1)
    a = lead.update(T1, 1, a["version"], stage="build", comment="started on the first part")
    a = lead.link(T1, 1, a["version"], T2)
    a = lead.label(T1, 1, a["version"], add="urgent")
    a = lead.update(T1, 1, a["version"], stage="review", sets={"size": "l"})
    b = lead.update(T2, 1, b["version"], blocked="acme-site:acme-plan/v1/T9")
    b = lead.update(T2, 1, b["version"], unblock=True)
    b = lead.close(T2, 1, b["version"], "done")
    assert (a["task"]["stage"], b["task"]["stage"], c["task"]["closed_reason"]) == ("review", "done", "carried to v2")
    before = {t: native(lead, t, bx) for t in (T1, T2, T3)}
    assert before[T1]["labels"] == ["api", "urgent"] and before[T1]["deps"] == [bx.A.bd_id(T2)]
    assert before[T1]["comments"] == ["started on the first part"] and before[T2]["close_reason"] == "done"
    assert before[T1]["status"] == "in_progress" and before[T2]["status"] == "closed"

    fresh = disk.store(container="c2")                       # a new container
    out = fresh.start(1)
    assert out["restored"] == b["generation"] and out["skipped"] == [] and out["conflicts"] == []
    manifest = json.loads(fresh.fs.read(f"gen/{b['generation']}/manifest.json"))
    assert fresh.export() == lead.export()                   # checked against the manifest's tasks.jsonl
    assert {t: native(fresh, t, bx) for t in (T1, T2, T3)} == before   # ids, stages, labels, links, comments,
    assert before[T1]["history"] >= 5                          # close reasons and Beads' own history
    assert manifest["head"] == lead.head()
    assert fresh.db_tasks() == lead.db_tasks()

    monkeypatch.setenv("PATH", "/nonexistent")              # reads need no bd
    reader = disk.store(role="orchestrator", container="reader")
    listed = reader.list()
    assert listed["generation"] == out["generation"]
    assert {t["id"]: t["stage"] for t in listed["tasks"]} == {T1: "review", T2: "done", T3: "done"}
    got = reader.get(T1)
    assert got["task"]["labels"] == ["api", "urgent"] and got["task"]["waits_on"] == [T2]
    assert [h["change"] for h in got["history"]][-1] == "stage review; set size"
    assert reader.list(stage="done")["tasks"][0]["closed_reason"] in ("done", "carried to v2")


def test_a_write_needs_the_base_it_read(disk):
    lead = disk.store()
    a = lead.create({"id": T1, "title": "Build the first part"}, 1)
    lead.update(T1, 1, a["version"], comment="one reader's change")
    with pytest.raises(Refused, match="changed since you read it"):
        lead.update(T1, 1, a["version"], comment="another reader's change, from the same read")
    with pytest.raises(Refused, match="done tasks are never changed"):
        t = lead.get(T1)["task"]
        c = lead.close(T1, 1, t["version"], "done")
        lead.update(T1, 1, c["version"], comment="after it was done")


# --------------------------------------------------------------------------
# Check 8: other writers
# --------------------------------------------------------------------------

def test_the_orchestrator_writes_only_under_a_raised_lead_number_in_a_new_epoch(disk, bx):
    lead = disk.store()
    a = lead.create({"id": T1, "title": "Build the first part"}, 1)
    orch = disk.store(role="orchestrator", container="orchestrator")
    with pytest.raises(Refused, match="raised lead number"):
        orch.close(T1, 1, a["version"], "superseded by v2")   # not raised: refused
    with pytest.raises(Refused, match="stale lead number"):
        disk.store(role="orchestrator", container="orchestrator2").close(T1, 2, a["version"], "superseded by v2")
    with pytest.raises(Refused, match="only its lead"):
        disk.store(role="coder-1", container="coder").close(T1, 1, a["version"], "done")
    disk.set_lead(2)                                         # agents raise-lead
    orch = disk.store(role="orchestrator", container="orchestrator3")
    out = orch.close(T1, 2, a["version"], "superseded by v2")
    gen = bx.snap.parse(out["generation"])
    assert gen["lead"] == 2 and gen["epoch"] != bx.snap.parse(a["generation"])["epoch"]
    assert out["task"]["closed_reason"] == "superseded by v2" and out["task"]["updated_by"] == "orchestrator"
    with pytest.raises(Refused, match="stale lead number"):
        lead.update(T1, 1, a["version"], comment="the old lead")


def test_the_orchestrator_and_the_lead_never_write_under_one_number_on_an_empty_store(disk):
    orch = disk.store(role="orchestrator", container="orchestrator")
    with pytest.raises(Refused, match="raised lead number"):
        orch.create({"id": T1, "title": "Build the first part"}, 1)   # number 1 was never raised
    lead = disk.store()
    lead.create({"id": T2, "title": "Build the second part"}, 1)
    with pytest.raises(Refused, match="raised lead number"):
        orch.create({"id": T3, "title": "Build the third part"}, 1)
    disk.set_lead(2)                                         # raised: but the lead also starts under 2
    disk.store(container="lead-again").start(2)
    with pytest.raises(Refused, match="in use by another writer"):
        disk.store(role="orchestrator", container="orchestrator2").create({"id": T3, "title": "Build the third part"}, 2)
    disk.set_lead(3)                                         # raised again: the orchestrator alone holds 3
    out = disk.store(role="orchestrator", container="orchestrator3").create({"id": T3, "title": "Build the third part"}, 3)
    reader = disk.store(role="steward", container="reader")
    assert sorted(t["id"] for t in reader.list()["tasks"]) == [T2, T3]   # every reported write is in the store
    assert out["conflicts"] == [] and reader.confirm()["conflicts"] == []


@pytest.mark.parametrize("call", ["create", "start", "new store"])
def test_a_refused_orchestrator_call_saves_nothing_under_the_leads_number(disk, call):
    lead = disk.store()
    lead.create({"id": T1, "title": "Build the first part"}, 1)
    before = disk.files()
    orch = disk.store(role="orchestrator", container="orchestrator")
    with pytest.raises(Refused, match="raised lead number"):
        if call == "create":
            orch.create({"id": T2, "title": "Build the second part"}, 1)
        else:
            orch.start(1, new_store=call == "new store")
    assert disk.files() == before                             # no file: nothing outranks the lead's copy
    disk.set_lead(2)
    with pytest.raises(Refused, match="in use by another writer"):   # raised, but the lead already holds 2
        disk.store(container="lead-2").start(2)
        disk.store(role="orchestrator", container="orchestrator-2").start(2)
    after_raise = disk.files()
    with pytest.raises(Refused, match="in use by another writer"):
        disk.store(role="orchestrator", container="orchestrator-3").create({"id": T2, "title": "Two"}, 2)
    assert disk.files() == after_raise
    w = disk.store(container="lead-2").create({"id": T3, "title": "Build the third part"}, 2)
    reader = disk.store(role="steward", container="reader")
    assert sorted(t["id"] for t in reader.list()["tasks"]) == [T1, T3]   # every reported write is in the store
    assert reader.list()["generation"] == w["generation"] and reader.confirm()["conflicts"] == []


def test_two_calls_in_one_container_are_serialized_by_the_local_lock(disk):
    disk.store().start(1)
    inside, overlaps, results = [0], [], []

    def busy(store):
        inside[0] += 1
        if inside[0] > 1:
            overlaps.append(True)
        time.sleep(0.3)
        inside[0] -= 1

    hooks = {"after_db": busy}

    def write(task):
        results.append(disk.store(hooks=hooks).create({"id": task, "title": task}, 1))

    threads = [threading.Thread(target=write, args=(t,)) for t in (T1, T2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert overlaps == [] and len(results) == 2
    assert sorted(r["version"]["seq"] for r in results) == [2, 3]


# --------------------------------------------------------------------------
# Confirming a write
# --------------------------------------------------------------------------

def test_the_shipped_waits_are_two_minutes_and_fifteen_seconds(disk, bx):
    assert (bx.A.CONFIRM_WAIT_S, bx.A.WAIT_15S) == (120, 15)
    s = bx.A.BeadsStore(records.make_ctx(disk.root, role=bx.LEAD), bx.FACTORY, local=disk.tmp / "x")
    assert (s.confirm_wait, s.wait_15s, s.confirm_mode) == (120, 15, "second_session")


def test_a_second_session_confirms_the_write(world, bx):
    steward = world.store(role="steward", container="steward")
    lead = world.store(confirm="second_session", hooks={"during_wait": lambda s: steward.confirm()})
    t0 = world.clock.now()
    out = lead.create({"id": T1, "title": "Build the first part"}, 1)
    assert out["confirmed"] is True and out["confirmed_by"] == "steward"
    assert world.clock.now() - t0 < 120
    rec = json.loads(world.folder("x").read(f"confirm/{out['generation']}-steward.json"))
    assert rec["result"] == "ok" and rec["generation"] == out["generation"]
    world.settle()
    assert "confirmed" not in steward.get(T1)


def test_with_no_second_session_the_write_is_saved_not_confirmed_after_two_minutes(world):
    lead = world.store(confirm="second_session")
    lead.start(1)                                              # its arrival window is a start's, not the write's
    t0 = world.clock.now()
    out = lead.create({"id": T1, "title": "Build the first part"}, 1)
    assert out["confirmed"] is False and out["note"] == "saved, not confirmed"
    assert 120 <= world.clock.now() - t0 < 122
    world.settle()
    reader = world.store(role="orchestrator", container="orchestrator", confirm="second_session")
    assert reader.get(T1)["confirmed"] is False and reader.list()["tasks"][0]["confirmed"] is False
    done = reader.confirm()                                    # the next confirming session confirms it
    assert out["generation"] in done["confirmed"]
    assert "confirmed" not in reader.get(T1)
    assert reader.confirm()["confirmed"] == []                 # once per role


def test_the_lead_never_confirms_its_own_write(disk):
    with pytest.raises(Refused, match="orchestrator or the steward"):
        disk.store().confirm()


def test_a_generation_read_back_bad_is_a_conflict_not_dropped(disk, bx):
    def spoil_then_confirm(store):
        gen = store.state()["parent"]
        p = disk.base / "gen" / gen / "backup.tgz"
        if p.read_bytes()[:2] == b"\x1f\x8b":
            p.write_bytes(b"not the backup")                  # a copy that arrived broken (test only)
        disk.store(role="orchestrator", container="orchestrator").confirm()

    lead = disk.store(confirm="second_session", hooks={"during_wait": spoil_then_confirm})
    out = lead.create({"id": T1, "title": "Build the first part"}, 1)
    assert out["confirmed"] is False and out["bad"] and "conflict" in out["note"]
    rec = json.loads(disk.folder("x").read(f"confirm/{out['generation']}-orchestrator.json"))
    assert rec["result"] == "bad" and rec["problems"] == ["backup.tgz: size or hash differs from the manifest"]


def test_wait_15s_waits_fifteen_seconds(disk):
    lead = disk.store(confirm="wait_15s")
    lead.start(1)
    t0 = disk.clock.now()
    out = lead.create({"id": T1, "title": "Build the first part"}, 1)
    assert out["confirm"] == "wait_15s" and disk.clock.now() - t0 == 15


def test_the_cli_runs_the_operations(disk, bx, monkeypatch):
    monkeypatch.setenv("NS_TASK_STORE_LOCAL", str(disk.tmp / "cli-local"))
    monkeypatch.setenv("NS_TEST_TASK_STORE_WAIT_S", "0.2")    # the tests' own setting: shorter waits
    ctx = records.make_ctx(disk.root, role=bx.LEAD)
    f = ["--factory", bx.FACTORY]
    made = bx.A.cli(["create", *f, "--lead-number", "1", "--set", f"id={T1}", "--set", "title=Build it"], ctx)
    assert made["confirmed"] is False and made["note"] == "saved, not confirmed"
    base = f"{made['version']['generation']}:{made['version']['seq']}"
    moved = bx.A.cli(["update", T1, *f, "--lead-number", "1", "--base", base, "--stage", "build"], ctx)
    assert moved["task"]["stage"] == "build"
    with pytest.raises(UsageError, match="--base"):
        bx.A.cli(["update", T1, *f, "--lead-number", "1", "--stage", "review"], ctx)
    steward = records.make_ctx(disk.root, role="steward")
    assert moved["generation"] in bx.A.cli(["confirm", *f], steward)["confirmed"]
    assert bx.A.cli(["get", T1, *f], steward)["task"]["stage"] == "build"
    assert [t["id"] for t in bx.A.cli(["list", *f, "--stage", "build"], steward)["tasks"]] == [T1]


def test_every_file_the_store_writes_has_the_contracts_shape(disk, bx):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    docs = [json.loads(p.read_text()) for p in (CORE / "schemas").rglob("*.json")]
    reg = referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])
    store_id = json.loads((CORE / "schemas" / "adapters" / "task-store.schema.json").read_text())["$id"]
    adapter_doc = records.parse_yaml((CORE / "adapters" / "task_store" / "beads" / "adapter.yaml").read_text())

    def errors(pointer, doc):
        v = jsonschema.Draft202012Validator({"$ref": store_id + pointer}, registry=reg)
        return [e.message for e in v.iter_errors(doc)]

    assert errors("", adapter_doc) == []
    lead = disk.store()
    a = lead.create({"id": T1, "title": "Build the first part"}, 1)
    lead.update(T1, 1, a["version"], stage="build")
    disk.store(role="steward", container="steward").confirm()
    fs = disk.folder("x")
    gens, journal, confirms = fs.list("gen"), fs.list("journal"), fs.list("confirm")
    assert len(gens) == 3 and len(journal) == 2 and len(confirms) == 3
    for g in gens:
        assert errors("#/$defs/generation_manifest", json.loads(fs.read(f"gen/{g}/manifest.json"))) == []
    for j in journal:
        assert errors("#/$defs/journal_entry", json.loads(fs.read(f"journal/{j}"))) == []
    for c in confirms:
        assert errors("#/$defs/confirm_file", json.loads(fs.read(f"confirm/{c}"))) == []


def test_a_confirming_role_never_confirms_a_generation_it_wrote(disk, bx):
    lead = disk.store()
    a = lead.create({"id": T1, "title": "Build the first part"}, 1)
    disk.set_lead(2)
    orch = disk.store(role="orchestrator", container="orchestrator")
    w = orch.close(T1, 2, a["version"], "superseded by v2")
    out = orch.confirm()
    assert w["generation"] in out["own"] and w["generation"] not in out["confirmed"]
    assert a["generation"] in out["confirmed"]                 # the lead's: read back by a second session
    other = disk.store(role="orchestrator", container="orchestrator-later").confirm()
    assert w["generation"] in other["own"]                     # its journal names the orchestrator: still its own
    assert w["generation"] in disk.store(role="steward", container="steward").confirm()["confirmed"]


def test_two_restores_from_one_parent_are_a_health_item(disk, bx):
    lead = disk.store()
    a = lead.create({"id": T1, "title": "Build the first part"}, 1)
    fs = disk.folder("x")
    m = json.loads(fs.read(f"gen/{a['generation']}/manifest.json"))
    lines = []
    for epoch in ("20261231T090000Zaaaa", "20261231T090000Zbbbb"):   # a late listing: two restores of one copy
        name = bx.snap.name(1, epoch, 1)
        files = [bx.snap.file_entry(f["name"], fs.read(f"gen/{a['generation']}/{f['name']}")) for f in m["files"]]
        for f in m["files"]:
            disk.put(f"gen/{name}/{f['name']}", fs.read(f"gen/{a['generation']}/{f['name']}"))
        disk.put(f"gen/{name}/manifest.json", bx.snap.canonical(
            bx.snap.manifest_for(name, a["generation"], 1, None, m["head"], files, "2026-12-31T09:00:00Z")))
        lines.append(bx.snap.line_of(name))
    health = disk.store(role="steward", container="steward").confirm()["health"]
    assert health == [{"parent": a["generation"], "lines": sorted(lines),
                       "why": "restored from one parent; ordered by the epoch's time"}]
