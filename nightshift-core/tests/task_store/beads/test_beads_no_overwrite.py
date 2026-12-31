"""beads T2, check 4: no adapter call renames over, edits or deletes an existing file in task-store/.

Names, sizes and hashes of every file in task-store/ are listed before and after every operation, and at every
named step inside each write (adapter.HOOK_POINTS): a file once listed is there afterwards with the same size and
hash. The ``.part`` names are each writer's own unfinished files, never listed and never read; a ``.part`` is
renamed only to a name that doesn't exist yet. On the double the folder itself records every rename over, edit or
delete, and there are none. The double's own rules (late arrival, open files invisible, rename replaces, exclusive
create refused, no hard links) are checked here too. Everything here is made up.
"""

from __future__ import annotations

import pytest

from folder_double import SharedFolder, SimClock
from nslib import Refused

T1, T2 = "acme-plan/v1/T1", "acme-plan/v1/T2"


class Guard:
    """Every listed file stays, unchanged. Called at every step and after every operation."""

    def __init__(self, world):
        self.world, self.seen, self.checks = world, {}, 0

    def __call__(self, *_):
        now = {n: v for n, v in self.world.files().items() if not n.endswith(".part")}
        for name, was in self.seen.items():
            assert now.get(name) == was, f"{name} was renamed over, edited or deleted"
        self.seen.update(now)
        self.checks += 1


def test_no_operation_renames_over_edits_or_deletes_a_file(world, bx):
    guard = Guard(world)
    hooks = {p: guard for p in bx.A.HOOK_POINTS}
    lead = world.store(hooks=hooks)
    guard()
    s = lead.start(1)
    guard()
    a = lead.create({"id": T1, "title": "Build the first part", "labels": ["api"]}, 1)
    b = lead.create({"id": T2, "title": "Build the second part"}, 1)
    guard()
    a = lead.update(T1, 1, a["version"], stage="build", comment="started")
    a = lead.update(T1, 1, a["version"], blocked="waiting on a design answer")
    a = lead.update(T1, 1, a["version"], unblock=True, sets={"size": "s"})
    a = lead.label(T1, 1, a["version"], add="urgent")
    a = lead.label(T1, 1, a["version"], remove="urgent")
    a = lead.link(T1, 1, a["version"], T2)
    b = lead.close(T2, 1, b["version"], "done")
    guard()
    with pytest.raises(Refused):
        lead.update(T1, 1, b["version"], stage="review")      # refused: nothing written
    with pytest.raises(Refused):
        lead.create({"id": T1, "title": "Again"}, 1)
    guard()
    world.settle()
    world.store(role="steward", container="steward").confirm()
    guard()
    world.store(role="steward", container="steward").confirm()  # a second run writes nothing twice
    guard()
    with pytest.raises(bx.Crash):
        world.store(hooks={**hooks, "after_db": bx.crash_at("after_db")["after_db"]}).update(
            T1, 1, a["version"], stage="review")
    guard()
    world.settle()
    world.set_lead(2)
    new = world.store(container="c2", hooks=hooks)
    new.start(2)
    guard()
    new.update(T1, 2, new.get(T1)["task"]["version"], comment="carried on")
    guard()
    assert guard.checks > 40 and s["generation"] in str(guard.seen)
    if world.shared:
        assert world.shared.overwrites == []


def test_the_folder_writes_a_name_once_and_never_replaces_it(tmp_path, bx):
    fs = bx.snap.Folder(tmp_path / "task-store")
    fs.create("journal/a.json", b"first")
    with pytest.raises(bx.snap.Exists):
        fs.create("journal/a.json", b"second")
    assert fs.read("journal/a.json") == b"first"
    (tmp_path / "task-store" / "journal" / "b.json.part").write_bytes(b"another writer, half done")
    with pytest.raises(bx.snap.Exists):
        fs.create("journal/b.json", b"mine")                   # its .part name is taken: refused, not shared
    assert fs.list("journal") == ["a.json"]                    # a .part is never listed


def test_a_part_is_renamed_only_into_a_name_that_is_not_there(tmp_path, bx):
    fs = bx.snap.Folder(tmp_path / "task-store")

    def someone_else():                                        # the name appears between the write and the rename
        (tmp_path / "task-store" / "gen").mkdir(parents=True, exist_ok=True)
        (tmp_path / "task-store" / "gen" / "x").write_bytes(b"theirs")

    with pytest.raises(bx.snap.Exists):
        fs.create("gen/x", b"mine", between=someone_else)
    assert (tmp_path / "task-store" / "gen" / "x").read_bytes() == b"theirs"


def test_the_double_behaves_like_the_two_container_results():
    clock = SimClock()
    shared = SharedFolder(clock, delay=6.7)
    a, b = shared.view("a"), shared.view("b")
    h = shared.open_file("journal/x.json.part", "a")
    h.write(b"half")
    assert a.read("journal/x.json.part") is None and b.read("journal/x.json.part") is None  # open: invisible
    h.write(b" and the rest")
    h.close()
    assert a.read("journal/x.json.part") == b"half and the rest"   # the writer sees it at once
    assert b.read("journal/x.json.part") is None                    # another container only once it arrives
    clock.advance(6.7)
    assert b.read("journal/x.json.part") == b"half and the rest"    # whole on arrival
    with pytest.raises(FileExistsError):
        shared.open_file("journal/x.json.part", "b")                 # exclusive create refused
    with pytest.raises(OSError):
        shared.link("journal/x.json.part", "journal/y.json")         # no hard links
    shared.write_closed("gen/y", b"one", "a", exclusive=True)
    shared.write_closed("gen/z", b"two", "a", exclusive=True)
    shared.rename("gen/z", "gen/y", "a")                             # rename replaces, and that is recorded
    assert a.read("gen/y") == b"two" and shared.overwrites == ["rename over gen/y"]
    shared.write_closed("gen/p", b"1", "a", exclusive=True)
    shared.write_closed("gen/q", b"2", "a", exclusive=True)
    clock.advance(5)
    seen = (b.read("gen/p"), b.read("gen/q"))
    assert seen != (None, b"2")                                      # never the second before the first


def test_late_arrival_is_at_most_ten_seconds():
    clock = SimClock()
    shared = SharedFolder(clock)
    for i in range(50):
        shared.write_closed(f"journal/{i}", b"x", "a", exclusive=True)
    clock.advance(10)
    b = shared.view("b")
    assert all(b.read(f"journal/{i}") == b"x" for i in range(50))
