"""beads T2, checks 5, 6 and 7: two leads keep one order, no dirty reads, and bad or older copies are skipped.

- Two leads (check 5): an old lead that keeps writing after it was replaced, even to a higher seq, is never used
  once the new lead's generation exists; the lead number is checked again after the journal write; the old lead's
  uncovered entries are conflicts for the next save and the steward, never applied and never lost; a lead
  restoring with a late listing starts a new epoch and never reuses a seq; a late entry off the restored line is
  a conflict, never replayed over newer work.
- Dirty reads (check 6): a reader during a save, at each step, gets the previous good generation or the new one,
  never a mix, names it, and runs no database tool; a manifest that fails its hash is "not there yet".
- Bad or older copies (check 7): a generation cut short, with a wrong hash, a missing file, a missing or corrupt
  manifest, or failing its post-restore check is skipped and flagged, and restore falls back to the last good one.

The ``world`` tests run on the real folder and on the double (check 7). Everything here is made up.
"""

from __future__ import annotations

import json

import pytest

from nslib import CheckFailed, Refused

T1, T2 = "acme-plan/v1/T1", "acme-plan/v1/T2"


def seeded(world):
    lead = world.store()
    t1 = lead.create({"id": T1, "title": "Build the first part"}, 1)
    world.settle()
    return lead, t1


def no_bd(store):
    def refuse(*a, **k):
        raise AssertionError("a reader ran bd")
    store.run_bd = refuse
    return store


# --------------------------------------------------------------------------
# Check 6: no dirty reads
# --------------------------------------------------------------------------

SAVE_POINTS = ["before_journal", "journal_part", "after_journal", "after_db", "gen_part:backup.tgz",
               "gen_part:tasks.jsonl", "before_manifest", "manifest_part", "after_manifest", "during_wait"]


def test_a_reader_during_a_save_gets_the_old_or_the_new_generation(world):
    _, t1 = seeded(world)
    reader = no_bd(world.store(role="steward", container="reader"))
    before = reader.get(T1)
    assert before["generation"] == t1["generation"]
    seen = {}

    def look(point):
        def fn(store):
            for _ in range(3):                                 # now, and as files arrive
                got = reader.get(T1)
                seen.setdefault(point, []).append((got["generation"], got["task"]["stage"]))
                world.clock.advance(4)
        return fn

    r = world.store(hooks={p: look(p) for p in SAVE_POINTS}).update(T1, 1, t1["version"], stage="build")
    world.settle()
    after = reader.get(T1)
    assert (after["generation"], after["task"]["stage"]) == (r["generation"], "build")
    assert sorted(seen) == sorted(SAVE_POINTS)                 # a read at every step of the save
    for point, reads in seen.items():                          # each the old generation or the new, never a mix
        assert set(reads) <= {(t1["generation"], "ready"), (r["generation"], "build")}, point
    assert (r["generation"], "build") in seen["during_wait"]   # the new one once its manifest is there


def test_reads_need_no_database_tool_and_name_their_generation(world, monkeypatch):
    lead, t1 = seeded(world)
    lead.update(T1, 1, t1["version"], stage="build", comment="started")
    world.settle()
    monkeypatch.setenv("PATH", "/nonexistent")                 # no bd anywhere
    reader = world.store(role="orchestrator", container="reader")
    listed = reader.list()
    got = reader.get(T1)
    assert listed["generation"] == got["generation"] and listed["generation"]
    assert [t["id"] for t in listed["tasks"]] == [T1]
    assert got["task"]["stage"] == "build" and got["task"]["comments"][0]["text"] == "started"
    assert reader.list(stage="build")["tasks"] and not reader.list(stage="ready")["tasks"]


def test_a_manifest_that_fails_its_hash_is_not_there_yet(world, bx):
    lead, t1 = seeded(world)
    good = t1["generation"]
    fs = world.folder("tamper")
    m = json.loads(fs.read(f"gen/{good}/manifest.json"))
    newer = bx.snap.name(1, m["epoch"], 9)
    for f in m["files"]:
        world.put(f"gen/{newer}/{f['name']}", fs.read(f"gen/{good}/{f['name']}"))
    half = {**m, "generation": newer, "seq": 9, "covers": 9}   # its hash is still the old manifest's
    world.put(f"gen/{newer}/manifest.json", json.dumps(half).encode())
    world.settle()
    got = no_bd(world.store(role="steward", container="reader")).get(T1)
    assert got["generation"] == good
    assert {"generation": newer, "why": "manifest fails its hash"} in got["skipped"]


# --------------------------------------------------------------------------
# Check 7: bad or older copies are skipped and flagged
# --------------------------------------------------------------------------

def _bad_copy(world, bx, good, how):
    """A newer generation than ``good`` (seq 9 on its line), broken in one way."""
    fs = world.folder("tamper")
    m = json.loads(fs.read(f"gen/{good}/manifest.json"))
    files = {f["name"]: fs.read(f"gen/{good}/{f['name']}") for f in m["files"]}
    name = bx.snap.name(1, m["epoch"], 9)
    entries = [bx.snap.file_entry(n, d) for n, d in files.items()]
    head = m["head"]
    if how == "wrong hash":
        files["tasks.jsonl"] = files["tasks.jsonl"].replace(b'"ready"', b'"build"')
    if how == "missing file":
        files.pop("backup.tgz")
    if how == "post-restore check fails":
        head = "not-the-restored-head"
    for n, d in files.items():
        world.put(f"gen/{name}/{n}", d)
    manifest = bx.snap.manifest_for(name, good, 9, None, head, entries, "2026-12-31T08:30:00Z")
    if how == "corrupt manifest":
        world.put(f"gen/{name}/manifest.json", b'{"generation": "' + name.encode() + b'", "hash"')
    elif how != "cut short":                                   # cut short: no manifest at all
        world.put(f"gen/{name}/manifest.json", bx.snap.canonical(manifest))
    world.settle()
    return name


@pytest.mark.parametrize("how", ["cut short", "wrong hash", "missing file", "corrupt manifest",
                                 "post-restore check fails"])
def test_a_bad_copy_is_skipped_and_flagged_and_restore_falls_back(disk, bx, how):
    world = disk
    _, t1 = seeded(world)
    bad = _bad_copy(world, bx, t1["generation"], how)
    if how != "post-restore check fails":                      # readers skip it too
        got = no_bd(world.store(role="steward", container="reader")).get(T1)
        assert got["generation"] == t1["generation"] and bad in [s["generation"] for s in got["skipped"]]
    new = world.store(container="c2")
    out = new.start(1)
    assert out["restored"] == t1["generation"]
    assert [s["generation"] for s in out["skipped"]] == [bad]
    assert new.db_tasks()[T1]["stage"] == "ready"


def test_with_no_good_copy_nothing_is_restored(disk, bx):
    _, t1 = seeded(disk)
    for p in sorted((disk.base / "gen").glob("*/manifest.json")):
        p.write_bytes(b"{")                                    # every copy arrived broken (test only)
    with pytest.raises(CheckFailed, match="no generation of this store checks out"):
        disk.store(container="c2").start(1)                    # rather than start an empty store over them
    assert (disk.base / "gen" / t1["generation"] / "backup.tgz").exists()


# --------------------------------------------------------------------------
# Check 5: two leads, one order
# --------------------------------------------------------------------------

def test_an_old_lead_that_keeps_writing_is_never_used_once_the_new_one_has_saved(world, bx):
    old, t1 = seeded(world)
    world.set_lead(2)                                          # the lead was replaced
    new = world.store(container="c2")
    started = new.start(2)
    assert started["restored"] == t1["generation"] and started["generation"].startswith("L2-")
    with pytest.raises(Refused, match="stale lead number"):
        old.update(T1, 1, t1["version"], stage="build")       # step 2 stops it

    # One that slips past both checks (agents.json reached it late) journals a higher seq on its old line. Its
    # own guard saves nothing once it sees the new lead's generation; on the double it may not see it yet.
    world.set_lead(1)
    slipped = world.store(hooks={"after_lead_check": lambda s: world.set_lead(2)})
    try:
        late = slipped.update(T1, 1, t1["version"], stage="build")["generation"]
        assert world.kind == "double"                          # saved only where the new copy hadn't arrived
    except Refused as exc:
        assert "the store moved on" in str(exc)
        late = next(n[:-5] for n in world.folder("x").list("journal") if n.startswith("L1-") and "-S3-" in n)
    assert late.startswith("L1-") and bx.snap.parse(late)["seq"] == 3
    world.settle()

    reader = world.store(role="steward", container="reader")
    assert reader.get(T1)["generation"] == started["generation"]      # never used
    assert reader.get(T1)["task"]["stage"] == "ready"
    nxt = new.update(T1, 2, new.get(T1)["task"]["version"], comment="the new lead's work")
    assert [c["entry"] for c in nxt["conflicts"]] == [late]   # listed by the next save
    assert [c["entry"] for c in reader.confirm()["conflicts"]] == [late]  # and the steward
    fresh = world.store(container="c3")
    out = fresh.start(2)
    assert out["restored"] == nxt["generation"]
    assert fresh.db_tasks()[T1]["stage"] == "ready"           # never applied
    assert [c["entry"] for c in out["conflicts"]] == [late]  # never lost


def test_the_lead_number_is_checked_again_after_the_journal_write(world, bx):
    old, t1 = seeded(world)
    replaced = world.store(hooks={"after_journal": lambda s: world.set_lead(2)})
    with pytest.raises(Refused, match="handed over, not confirmed"):
        replaced.update(T1, 1, t1["version"], stage="build")
    world.settle()
    assert [n for n in world.folder("x").list("journal") if "-S3-" in n]   # the entry stays in the journal
    new = world.store(container="c2")
    out = new.start(2)                                         # its restore hadn't saved yet: it replays it
    assert new.db_tasks()[T1]["stage"] == "build" and out["replayed"]["seq"] == 3
    with pytest.raises(Refused, match="changed since you read it"):
        new.update(T1, 2, t1["version"], stage="build")       # the caller's repeat is safe


def test_an_entry_left_after_the_new_leads_first_save_is_a_conflict(world, bx):
    old, t1 = seeded(world)
    world.set_lead(2)
    new = world.store(container="c2")
    new.start(2)
    world.set_lead(1)
    with pytest.raises(Refused, match="handed over"):
        world.store(hooks={"after_journal": lambda s: world.set_lead(2)}).update(T1, 1, t1["version"], stage="build")
    world.settle()
    r = new.update(T1, 2, new.get(T1)["task"]["version"], comment="newer work")
    assert len(r["conflicts"]) == 1 and r["conflicts"][0]["entry"].startswith("L1-")
    assert new.db_tasks()[T1]["stage"] == "ready"


def test_a_lead_restoring_inside_the_arrival_window_starts_a_new_epoch_with_everything(world, bx):
    _, t1 = seeded(world)
    r = world.store(wait_15s=0).update(T1, 1, t1["version"], stage="build")  # not yet in other containers
    t2 = world.store(wait_15s=0).create({"id": T2, "title": "Build the second part"}, 1)
    again = world.store(container="c2")
    out = again.start(1)                                       # lists, waits out the window, lists again
    assert out["restored"] == t2["generation"] and out["conflicts"] == []
    assert {t: v["stage"] for t, v in again.db_tasks().items()} == {T1: "build", T2: "ready"}
    assert bx.snap.line_of(out["generation"]) != bx.snap.line_of(r["generation"])  # a new epoch
    seen = world.folder("x")
    for names in (seen.list("gen"), seen.list("journal")):    # no seq of a line is ever used twice
        keys = [(bx.snap.parse(n.removesuffix(".json"))["line"], bx.snap.parse(n.removesuffix(".json"))["seq"])
                for n in names]
        assert len(set(keys)) == len(keys)


def test_a_start_never_takes_files_still_arriving_for_an_empty_store(world, bx):
    lead = world.store(wait_15s=0)
    lead.create({"id": T1, "title": "Build the first part"}, 1)
    lead.create({"id": T2, "title": "Build the second part"}, 1)   # the lead is replaced seconds later
    world.set_lead(2)
    new = world.store(container="c2")
    out = new.start(2)
    assert out["restored"] is not None and sorted(new.db_tasks()) == [T1, T2]
    world.settle()
    assert sorted(t["id"] for t in world.store(role="steward", container="reader").list()["tasks"]) == [T1, T2]


def test_a_listing_that_keeps_changing_stops_the_start(disk, bx):
    lead, _ = seeded(disk)
    n = [0]

    def another_writer_saving(store):
        n[0] += 1
        disk.put(f"journal/{bx.snap.name(1, lead.state()['epoch'], 50 + n[0])}.json", b"{}")

    with pytest.raises(CheckFailed, match="kept changing"):
        disk.store(container="c2", hooks={"start_window": another_writer_saving}).start(1)


def test_a_generation_of_a_lower_lead_is_never_used_once_a_higher_one_exists(world, bx):
    old, t1 = seeded(world)
    world.set_lead(2)
    new = world.store(container="c2")
    s = new.start(2)
    world.settle()
    world.set_lead(1)                                          # the old lead writes on under number 1
    late = world.store(hooks={"after_lead_check": lambda st: world.set_lead(2)})
    before = {n for n in world.folder("x").list("gen")}
    with pytest.raises(Refused, match="the store moved on"):
        late.update(T1, 1, t1["version"], stage="review")      # its own guard: nothing saved over newer work
    world.settle()
    assert set(world.folder("x").list("gen")) == before
    ordered, _ = bx.snap.generations(world.folder("x"))
    assert ordered[0]["generation"] == s["generation"]
    world.settle()
    assert [c["task"] for c in new.conflicts()] == [T1]        # the journaled write: a conflict, not lost


def test_every_writer_saves_nothing_once_its_own_number_moved_on(world, bx):
    lead, t1 = seeded(world)
    second = world.store(container="second-writer")            # made up: another container under the same number
    other = second.start(1)
    world.settle()
    before = set(world.folder("x").list("gen"))
    with pytest.raises(Refused, match="the store moved on: restart to restore"):
        lead.update(T1, 1, t1["version"], stage="build")
    world.settle()
    assert set(world.folder("x").list("gen")) == before        # nothing saved
    entry = [n for n in world.folder("x").list("journal") if bx.snap.parse(n[:-5])["seq"] == 3]
    assert entry                                               # the write stays in the journal
    again = world.store()                                       # the restart, in the same container
    out = again.start(1)
    assert out["restored"] == other["generation"]
    assert [c["entry"] for c in out["conflicts"]] == [entry[0][:-5]]   # off the restored line: the usual rule
