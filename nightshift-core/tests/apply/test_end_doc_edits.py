"""Ending a factory withdraws its pending doc edits (plan learning v1, T5): acceptance check 6.

The made-up two-factory project of end_support, with doc edits of both factories in lessons/. Ending dev writes
one ledger ``withdrawn`` per dev edit still open or accepted, citing the end change, and mirrors ``withdrawn``;
answered-and-closed edits, the inbox and content's edits are left alone.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apply_helpers import approve, drive, ok, run, validate, write
from end_support import build, propose_end
from nslib import adapters, hashing, ledger, records
from nslib.effective import read_change

STATES = {"de01": "open", "de02": "accepted", "de03": "rejected", "de04": "applied", "de05": "dropped"}


@pytest.fixture
def outside_adapter(tmp_path, monkeypatch):
    """The project's code host adapter, installed (as in test_end.py)."""
    folder = tmp_path / "adapters" / "code_host" / "example-host"
    folder.mkdir(parents=True)
    (folder / "adapter.py").write_text("def cli(argv, ctx):\n    return {}\n")
    (folder / "adapter.yaml").write_text("adapter: example-host\nrole: code_host\noperations: [create_branch]\n"
                                         "outside_rows:\n  - \"a made-up deploy key the factory added\"\n")
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "adapters" / role, *real(role)])


def doc_edit(root, suffix, factory, state, n):
    eid = f"steward-20261230T0900{n:02d}Z-{suffix}"
    fields = {"id": eid, "number": None, "factory": factory, "doc": f"factories/{factory}/context/notes.md",
              "doc_kind": "reference", "place": "# Notes", "action": "add", "old": None,
              "new": f"- A made-up note {n}.", "why": "made up", "origins": [f"lead-20261230T08000{n}Z-ls0{n}"],
              "state": state, "first_shown": None, "written_at": "2026-12-30T09:00:00Z", "role": "steward"}
    path = write(Path(root) / "lessons" / "2026-12" / f"{eid}.md", fields)
    number = ok(root, "steward", "number", "give", "L", "--for", eid, "--hash", hashing.digest_file(path))["number"]
    assert number == f"L-{n}"
    write(path, {**fields, "number": number})
    return eid


def edits(root):
    out = {}
    for p in sorted((Path(root) / "lessons").glob("*/*.md")):
        f = records.read(p)[0]
        out[f["id"]] = f
    return out


@pytest.fixture
def project(tmp_path):
    root = build(tmp_path)
    ids = {s: doc_edit(root, s, "dev", state, i + 1) for i, (s, state) in enumerate(STATES.items())}
    ids["other"] = doc_edit(root, "ot01", "content", "open", 6)
    # A lesson in the inbox is not a doc edit: never withdrawn.
    inbox = Path(root) / "lessons" / "inbox" / "lead-20261230T080009Z-ls09.md"
    write(inbox, {"id": "lead-20261230T080009Z-ls09", "factory": "dev", "state": "open"})
    return root, ids, inbox


def end_dev(root, tmp_path):
    out = propose_end(root, tmp_path, docs_to={"factories/dev/context/notes.md": "editor"})[1]
    assert validate(root, out["id"])[0] == 0
    if out["class"] == "loosen":
        approve(root, out["id"], out["hash"], factory="dev")
    drive(root, out["id"], factory="dev")
    return out


def test_ending_a_factory_withdraws_its_open_and_accepted_doc_edits(project, tmp_path, outside_adapter):
    root, ids, inbox = project
    inbox_before = inbox.read_bytes()
    change = end_dev(root, tmp_path)
    fields = read_change(root, change["id"])[0]
    assert fields["status"] == "active"

    withdrawn = [e for e in ledger.events(root, kind="withdrawn") if str(e.get("request", "")).startswith("steward-")]
    assert sorted(e["request"] for e in withdrawn) == sorted([ids["de01"], ids["de02"]])
    for e in withdrawn:
        assert e["source"] == {"kind": "file", "id": f"changes/{change['id']}.md"}
        assert e["hash"] == fields["hash"] and e["factory"] == "dev" and e["role"] == "orchestrator"
        assert f"factory dev ended (change {change['id']})" in e["reason"]
        assert "doc edit L-" in e["reason"]

    after = edits(root)
    assert after[ids["de01"]]["state"] == "withdrawn" and after[ids["de02"]]["state"] == "withdrawn"
    assert [after[ids[s]]["state"] for s in ("de03", "de04", "de05")] == ["rejected", "applied", "dropped"]
    assert after[ids["other"]]["state"] == "open"  # another factory's edit stays
    assert inbox.read_bytes() == inbox_before
    for eid in (ids["de01"], ids["de02"]):
        assert records.bad_values("doc-edit", after[eid]) == []  # withdrawn is a state of the schema


def test_the_end_step_is_safe_to_repeat(project, tmp_path, outside_adapter):
    root, ids, _ = project
    change = end_dev(root, tmp_path)
    # A repeat of the requests step (a resumed apply) finds the edits closed and writes no second event.
    from types import SimpleNamespace
    from nslib import apply as apply_mod
    fields, _, _, _ = read_change(root, change["id"])
    ctx = SimpleNamespace(root=Path(root), role="orchestrator", run=None, command="change apply",
                          now=records.parse_time("2026-12-30T10:00:00Z"))
    closed = {e.get("request") for e in ledger.events(root) if e.get("kind") == "withdrawn"}
    apply_mod._withdraw_doc_edits(ctx, change["id"], "dev", fields["hash"], closed)
    withdrawn = [e for e in ledger.events(root, kind="withdrawn") if e.get("request") in (ids["de01"], ids["de02"])]
    assert len(withdrawn) == 2


def test_a_withdrawn_edit_is_never_answered_or_applied(project, tmp_path, outside_adapter):
    root, ids, _ = project
    end_dev(root, tmp_path)
    write(Path(root) / "reports" / "2026-12-30.md", {"shown": ["L-1", "L-2"]}, "# Daily report\n")
    assert run(root, "orchestrator", "lessons", "answer", "L-1", "accept", "--source", "msg_Owner0001")[0] == 3
    assert run(root, "editor", "lessons", "apply", "L-2")[0] == 3
    assert ledger.events(root, kind="doc-edit") == [] and ledger.events(root, kind="doc-applied") == []
