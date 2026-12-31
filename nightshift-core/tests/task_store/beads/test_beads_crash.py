"""beads T2, check 3: the lead dies at any step, and a fresh copy restores every journaled write exactly once.

The lead is stopped at each named step of a write (adapter.HOOK_POINTS: before, during and after the journal
file; after the lead check and the database write; during each generation file; before, during and after the
manifest; during the wait), then a new lead restores in a fresh container. A write whose journal file was
complete is there once, with the same task id; no other write appears; a create repeated after the crash is
recognised by its fixed id; an update repeated after its first try was replayed is refused as "changed since you
read it"; a gap or a base mismatch stops the replay, and that entry and every later one are conflicts. A restart
in the same container throws the local database away. Each test runs on the real folder and on the double
(check 7), against the real bd. Everything here is made up.
"""

from __future__ import annotations

import pytest

from nslib import Refused

T1, T2 = "acme-plan/v1/T1", "acme-plan/v1/T2"
UNJOURNALED = ("before_journal", "journal_part")


def seeded(world):
    lead = world.store()
    t1 = lead.create({"id": T1, "title": "Build the first part"}, 1)
    return lead, t1


def changes(task, text):
    return [h for h in task["history"] if h["change"] == text]


@pytest.mark.parametrize("point", ["before_journal", "journal_part", "after_journal", "after_lead_check",
                                   "after_db", "gen_part:backup.tgz", "gen_part:tasks.jsonl", "before_manifest",
                                   "manifest_part", "after_manifest", "during_wait"])
def test_the_lead_dies_at_any_step_of_an_update(world, bx, point):
    assert point in bx.A.HOOK_POINTS
    _, t1 = seeded(world)
    dying = world.store(hooks=bx.crash_at(point))
    with pytest.raises(bx.Crash):
        dying.update(T1, 1, t1["version"], stage="build")
    world.settle()

    new = world.store(container="c2")
    out = new.start(1)
    tasks = new.db_tasks()
    assert set(tasks) == {T1}                                  # no other write appears
    assert out["conflicts"] == []
    if point in UNJOURNALED:                                   # never journaled: not there, and a repeat works
        assert tasks[T1]["stage"] == "ready" and changes(tasks[T1], "stage build") == []
        again = new.update(T1, 1, t1["version"], stage="build")
        assert again["task"]["stage"] == "build"
    else:                                                      # journaled: there exactly once
        assert tasks[T1]["stage"] == "build"
        assert len(changes(tasks[T1], "stage build")) == 1
        with pytest.raises(Refused, match="changed since you read it"):
            new.update(T1, 1, t1["version"], stage="build")   # the repeat isn't done twice
        assert len(changes(new.db_tasks()[T1], "stage build")) == 1


@pytest.mark.parametrize("point", ["journal_part", "after_journal", "after_db", "manifest_part", "during_wait"])
def test_a_create_repeated_after_the_crash_is_recognised_by_its_fixed_id(world, bx, point):
    seeded(world)
    dying = world.store(hooks=bx.crash_at(point))
    with pytest.raises(bx.Crash):
        dying.create({"id": T2, "title": "Build the second part"}, 1)
    world.settle()
    new = world.store(container="c2")
    new.start(1)
    if point in UNJOURNALED:
        assert set(new.db_tasks()) == {T1}
        new.create({"id": T2, "title": "Build the second part"}, 1)
    else:
        assert set(new.db_tasks()) == {T1, T2}
        with pytest.raises(Refused, match="already exists"):
            new.create({"id": T2, "title": "Build the second part"}, 1)
    assert sorted(new.db_tasks()) == [T1, T2]
    assert len(changes(new.db_tasks()[T2], "created")) == 1
    assert new.export().decode().count('"id":"t-acme-plan-v1-T2"') == 1


def test_review_then_build_then_review_again_keeps_all_three(world, bx):
    lead, t1 = seeded(world)
    r = lead.update(T1, 1, t1["version"], stage="review")
    r = lead.update(T1, 1, r["version"], stage="build")
    dying = world.store(hooks=bx.crash_at("after_db"))
    with pytest.raises(bx.Crash):
        dying.update(T1, 1, r["version"], stage="review")
    world.settle()
    new = world.store(container="c2")
    new.start(1)
    task = new.db_tasks()[T1]
    assert [h["change"] for h in task["history"]] == ["created", "stage review", "stage build", "stage review"]
    assert task["stage"] == "review"


def _entry(bx, lead_store, seq, base, fields, task=T1):
    st = lead_store.state()
    e = bx.snap.entry_for(bx.snap.name(st["lead"], st["epoch"], seq), "update", task, bx.LEAD,
                          "2026-12-31T08:05:00Z", base, fields)
    return e


def test_a_missing_seq_stops_the_replay_and_lists_the_rest_as_conflicts(world, bx):
    lead, t1 = seeded(world)                                   # seq 2 is the create
    later = _entry(bx, lead, 4, t1["version"], {"stage": "review"})   # seq 3 never arrived
    world.put(f"journal/{later['entry']}.json", bx.snap.canonical(later))
    world.settle()
    new = world.store(container="c2")
    out = new.start(1)
    assert new.db_tasks()[T1]["stage"] == "ready"              # not applied
    assert [c["entry"] for c in out["conflicts"]] == [later["entry"]]  # and not dropped
    assert out["replayed"] is None


def test_a_base_mismatch_stops_the_replay_there(world, bx):
    lead, t1 = seeded(world)
    wrong = _entry(bx, lead, 3, {"generation": t1["generation"].replace("-S2-", "-S1-"), "seq": 1},
                   {"stage": "review"})
    after = _entry(bx, lead, 4, t1["version"], {"stage": "build"})
    for e in (wrong, after):
        world.put(f"journal/{e['entry']}.json", bx.snap.canonical(e))
    world.settle()
    new = world.store(container="c2")
    out = new.start(1)
    assert new.db_tasks()[T1]["stage"] == "ready"
    assert sorted(c["entry"] for c in out["conflicts"]) == sorted([wrong["entry"], after["entry"]])
    assert out["replay_stopped_at"] == [wrong["entry"]]


def test_replay_applies_the_line_in_order_and_records_it(world, bx):
    lead, t1 = seeded(world)
    one = _entry(bx, lead, 3, t1["version"], {"stage": "build"})
    two = _entry(bx, lead, 4, {"generation": one["entry"], "seq": 3}, {"comment": "halfway"})
    for e in (one, two):
        world.put(f"journal/{e['entry']}.json", bx.snap.canonical(e))
    world.settle()
    new = world.store(container="c2")
    out = new.start(1)
    task = new.db_tasks()[T1]
    assert task["stage"] == "build" and [c["text"] for c in task["comments"]] == ["halfway"]
    assert task["version"] == {"generation": two["entry"], "seq": 4}
    assert out["replayed"] == {"line": bx.snap.line_of(t1["generation"]), "seq": 4}
    assert out["conflicts"] == []
    world.settle()                                             # replayed entries are never conflicts later
    assert world.store(role="steward", container="c3").confirm()["conflicts"] == []


def test_a_restart_in_the_same_container_throws_the_local_database_away(disk, bx):
    lead, _ = seeded(disk)
    lead.run_bd("create", "--title", "not journaled", "--json")   # a change only this container's database holds
    assert "not journaled" in lead.export().decode()
    again = disk.store()                                         # same container, same local disk
    again.start(1)
    assert "not journaled" not in again.export().decode()
    assert set(again.db_tasks()) == {T1}


def test_a_crash_mid_write_restores_before_the_next_write_in_the_same_container(disk, bx):
    lead, t1 = seeded(disk)
    lead.run_bd("create", "--title", "not journaled", "--json")
    with pytest.raises(bx.Crash):
        disk.store(hooks=bx.crash_at("after_journal")).update(T1, 1, t1["version"], stage="build")
    again = disk.store()                                         # the same container, after the crash
    read = again.get(T1)["task"]                                 # the newest saved generation: still ready
    assert read["stage"] == "ready"
    with pytest.raises(Refused, match="changed since you read it"):
        again.update(T1, 1, read["version"], comment="carry on")  # restored first: the build was replayed
    now = again.get(T1)["task"]
    assert now["stage"] == "build"
    out = again.update(T1, 1, now["version"], comment="carry on")
    assert [c["text"] for c in out["task"]["comments"]] == ["carry on"]
    assert "not journaled" not in again.export().decode()


@pytest.mark.parametrize("point", ["gen_part:backup.tgz", "before_manifest", "manifest_part"])
def test_a_crash_in_the_first_save_leaves_a_store_that_still_starts(world, bx, point):
    with pytest.raises(bx.Crash):
        world.store(hooks=bx.crash_at(point)).start(1)         # nothing was ever saved
    world.settle()
    before = world.files()
    out = world.store(container="c2").start(1)                 # goes on without --new-store
    assert out["restored"] is None and out["skipped"]
    assert all(s["why"] == "no manifest" for s in out["skipped"])   # the half generation: skipped and flagged
    after = world.files()
    assert all(after.get(k) == v for k, v in before.items())   # and never deleted
    world.store(container="c2").create({"id": T1, "title": "Build the first part"}, 1)


def test_an_empty_folder_for_a_factory_with_tasks_needs_the_orchestrators_new_store(disk, bx):
    tasks = disk.root / "factories" / bx.FACTORY / "tasks"
    tasks.mkdir(parents=True)
    (tasks / "acme-plan__v1__T1.md").write_text("---\nid: acme-plan/v1/T1\n---\n")
    with pytest.raises(bx.A.CheckFailed, match="--new-store"):
        disk.store().start(1)
    with pytest.raises(Refused, match="only the orchestrator"):
        disk.store().start(1, new_store=True)
    disk.set_lead(2)                                         # the orchestrator starts it under a raised number
    out = disk.store(role="orchestrator", container="orchestrator").start(2, new_store=True)
    assert out["restored"] is None and (tasks / "acme-plan__v1__T1.md").exists()


def test_a_store_with_saved_copies_none_good_refuses_and_names_new_store(disk, bx):
    lead, t1 = seeded(disk)
    for p in sorted((disk.base / "gen").glob("*/manifest.json")):
        p.write_bytes(b"{")                                    # every copy arrived broken (test only)
    with pytest.raises(bx.A.CheckFailed, match="--new-store"):
        disk.store(container="c2").start(1)
