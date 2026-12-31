"""lesson add and L-numbers (plan learning v1, T2): acceptance check 2, the writer rules for ``asked``,
and open L-numbers as ``lesson`` items in waiting.json.

Each test runs ns.py in-process on an empty project-files root, with agents.json holding a lead, a
worker and a reviewer of one made-up factory, and a stand-in policy hash.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ns  # noqa: E402
from nslib import effective, hashing, ledger, records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"
POLICY = "a" * 64
FACTORY = "acme"
EDIT = "steward-20261230T090000Z-d1e1"
OTHER_EDIT = "steward-20261230T090500Z-d2e2"


def lesson(**over):
    fields = {"factory": FACTORY, "origin": {"kind": "correction", "ref": "msg_Example0001"},
              "trust": "trusted", "text": "Run the linter before opening a PR.", "doc": None}
    fields.update(over)
    return fields


def edit(eid, **over):
    fields = {"skill": "0.1.0", "written_at": "2026-12-30T17:00:00+08:00", "role": "steward", "id": eid,
              "number": "L-1", "factory": FACTORY, "doc": f"factories/{FACTORY}/context/guidelines.md",
              "doc_kind": "reference", "place": "[R-1]", "action": "reword",
              "old": "[R-1] Run tests before a PR.", "new": "[R-1] Run tests and the linter before a PR.",
              "why": "The owner corrected a missed lint run twice.", "origins": ["orchestrator-20261230T060500Z-l1m2"],
              "state": "open", "first_shown": "2026-12-30T17:00:00+08:00"}
    fields.update(over)
    return fields


@pytest.fixture
def root(ns_root, monkeypatch):
    monkeypatch.setattr(effective, "policy_hash", lambda root, factory=None: POLICY)
    d = ns_root / "status"
    d.mkdir()
    agents = [{"role": role, "kind": kind, "factory": factory, "thread": "cmsg_01Example", "model": "opus",
               "standing": kind == "lead", "state": "running", "last_seen": NOW}
              for role, kind, factory in [("acme-lead", "lead", FACTORY), ("coder-1", "worker", FACTORY),
                                          ("reviewer-1", "reviewer", FACTORY), ("web-lead", "lead", "web")]]
    (d / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": agents}))
    return ns_root


@pytest.fixture
def run(root, capsys, tmp_path):
    """run(role, *args, fields=None) -> (exit code, JSON). ``fields`` goes to a --from file."""

    def _run(role, *args, fields=None):
        argv = ["--root", str(root), "--now", NOW, "--role", role, *args]
        if fields is not None:
            p = tmp_path / "in.md"
            p.write_text(records.join_front_matter(fields, ""))
            argv += ["--from", str(p)]
        code = ns.main(argv)
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    return _run


def save_edit(root, eid, **over):
    path = root / "lessons" / "2026-12" / f"{eid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(records.join_front_matter(edit(eid, **over), ""))
    return hashing.digest_file(path)


def inbox(root):
    d = root / "lessons" / "inbox"
    return sorted(p.name for p in d.glob("*.md")) if d.is_dir() else []


# --------------------------------------------------------------------------
# lesson add
# --------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["acme-lead", "orchestrator", "steward"])
def test_writers_add_one_new_file(run, root, role):
    code, out = run(role, "lesson", "add", fields=lesson())
    assert code == 0, out
    assert out["path"] == f"lessons/inbox/{out['id']}.md" and out["id"].startswith(role + "-")
    data, _ = records.read(root / out["path"])
    assert data["role"] == role and data["trust"] == "trusted" and data["written_at"]
    assert data["origin"] == {"kind": "correction", "ref": "msg_Example0001"}
    assert records.missing_fields("lesson", data) == [] and records.bad_values("lesson", data) == []
    code, again = run(role, "lesson", "add", fields=lesson())
    assert code == 0 and again["id"] != out["id"] and len(inbox(root)) == 2  # a new file, never an edit


@pytest.mark.parametrize("role", ["coder-1", "reviewer-1", "someone"])
def test_workers_reviewers_and_others_refused(run, root, role):
    code, out = run(role, "lesson", "add", fields=lesson())
    assert code == 3, out
    assert inbox(root) == []


def test_a_lead_writes_only_its_own_factory(run, root):
    assert run("web-lead", "lesson", "add", fields=lesson())[0] == 3
    assert run("acme-lead", "lesson", "add", fields=lesson(factory=None))[0] == 3
    assert run("orchestrator", "lesson", "add", fields=lesson(factory=None))[0] == 0  # project-wide


def test_no_origin_is_refused(run, root):
    fields = lesson()
    del fields["origin"]
    assert run("orchestrator", "lesson", "add", fields=fields)[0] == 3
    assert run("orchestrator", "lesson", "add", fields=lesson(origin={"kind": "correction", "ref": ""}))[0] == 3
    assert inbox(root) == []


@pytest.mark.parametrize("origin", [
    {"kind": "correction", "ref": "not a message id!"},
    {"kind": "rejected-approval", "ref": "R-12"},
    {"kind": "review-finding", "ref": "reviewer-1"},
    {"kind": "incident", "ref": "Deploy Broke"},
    {"kind": "decision", "ref": "D0"},
    {"kind": "decision", "ref": "Learning/v1/D1"},
    {"kind": "rumour", "ref": "x"},
    {"kind": "correction", "ref": "msg_1", "extra": 1},
])
def test_bad_origin_refs_are_refused(run, root, origin):
    code, out = run("orchestrator", "lesson", "add", fields=lesson(origin=origin))
    assert code == 2, out
    assert inbox(root) == []


@pytest.mark.parametrize("origin", [
    {"kind": "rejected-approval", "ref": "orchestrator-20261230T080000Z-ap01"},
    {"kind": "review-finding", "ref": "reviewer-1-20261230T070000Z-q1w2"},
    {"kind": "incident", "ref": "deploy-broke"},
    {"kind": "decision", "ref": "D3"},
    {"kind": "decision", "ref": "learning/v1/D1"},
])
def test_every_origin_kind_with_a_good_ref(run, root, origin):
    assert run("steward", "lesson", "add", fields=lesson(origin=origin))[0] == 0


def test_trust_is_stamped_and_an_untrusted_origin_cant_be_trusted(run, root):
    rid = "orchestrator-20261230T080000Z-ho01"
    path = root / "ledger" / "2026-12" / f"{rid}.md"
    path.parent.mkdir(parents=True)
    path.write_text(records.join_front_matter({"kind": "hand-off", "id": rid, "trust": "untrusted"}, ""))
    origin = {"kind": "rejected-approval", "ref": rid}
    assert run("acme-lead", "lesson", "add", fields=lesson(origin=origin))[0] == 3
    code, out = run("acme-lead", "lesson", "add", fields=lesson(origin=origin, trust="untrusted"))
    assert code == 0, out
    assert records.read(root / out["path"])[0]["trust"] == "untrusted"  # kept, never drafted
    fields = lesson()
    del fields["trust"]
    assert run("acme-lead", "lesson", "add", fields=fields)[0] == 2  # the writer must state it
    assert run("acme-lead", "lesson", "add", fields=lesson(trust="maybe"))[0] == 2


def test_lessons_subcommands_wait_for_their_tasks(run):
    for sub in ("answer", "apply"):  # built by learning T5: with no arguments, a usage error
        assert run("steward", "lessons", sub)[0] == 2


# --------------------------------------------------------------------------
# number give L and the writer rules for asked
# --------------------------------------------------------------------------

def test_steward_gives_an_l_number_once(run, root):
    h = save_edit(root, EDIT)
    code, out = run("steward", "number", "give", "L", "--for", EDIT, "--hash", h)
    assert code == 0, out
    assert out["number"] == "L-1"
    [ev] = ledger.events(root, kind="asked")
    assert ev["role"] == "steward" and ev["request"] == EDIT and ev["hash"] == h and ev["factory"] == FACTORY
    assert ev["source"] == {"kind": "file", "id": f"lessons/2026-12/{EDIT}.md"}
    code, out = run("steward", "number", "give", "L", "--for", EDIT, "--hash", h)
    assert code == 3 and "L-1" in out["error"]["message"]
    h2 = save_edit(root, OTHER_EDIT)
    assert run("steward", "number", "give", "L", "--for", OTHER_EDIT, "--hash", h2)[1]["number"] == "L-2"
    code, out = run("steward", "number", "find", "L-2")
    assert code == 0 and out["for"] == OTHER_EDIT


def test_no_such_doc_edit(run, root):
    lesson_id = run("steward", "lesson", "add", fields=lesson())[1]["id"]
    assert run("steward", "number", "give", "L", "--for", lesson_id, "--hash", "b" * 64)[0] == 4  # a lesson isn't an edit
    assert run("steward", "number", "give", "L", "--for", EDIT, "--hash", "b" * 64)[0] == 4


@pytest.mark.parametrize("role", ["acme-lead", "orchestrator", "coder-1", "reviewer-1"])
def test_only_the_steward_writes_an_l_asked(run, root, role):
    h = save_edit(root, EDIT)
    assert run(role, "number", "give", "L", "--for", EDIT, "--hash", h)[0] == 3
    assert ledger.events(root, kind="asked") == []


def test_the_steward_never_writes_an_r_asked(run, root, tmp_path):
    rid = "acme-lead-20261230T090000Z-r1q1"
    (root / "requests").mkdir()
    (root / "requests" / f"{rid}.md").write_text(records.join_front_matter({"id": rid, "factory": FACTORY}, ""))
    assert run("steward", "number", "give", "R", "--for", rid, "--hash", "b" * 64)[0] == 3
    assert run("steward", "ledger", "append", "asked", "--source", "file:x", "--hash", "b" * 64,
               "--set", "number=L-9", "--set", f"request={EDIT}")[0] == 3  # asked only through number give
    assert ledger.events(root, kind="asked") == []
    assert run("orchestrator", "number", "give", "R", "--for", rid, "--hash", "b" * 64)[0] == 0


# --------------------------------------------------------------------------
# status rebuild: open L-numbers in waiting.json
# --------------------------------------------------------------------------

def test_open_l_numbers_are_lesson_items(run, root):
    ids = [f"steward-20261230T09{m:02d}00Z-e{m:03d}" for m in range(4)]
    for eid in ids:
        h = save_edit(root, eid)
        assert run("steward", "number", "give", "L", "--for", eid, "--hash", h)[0] == 0
    # L-2 answered in the ledger, L-3's edit dropped after 7 days: neither is open
    ledger.append(records.make_ctx(root, role="orchestrator"), "doc-edit", factory=FACTORY,
                  source={"kind": "message", "id": "msg_Owner0001"}, hash="c" * 64,
                  fields={"number": "L-2", "action": "accepted", "old_hash": "d" * 64, "new_hash": "e" * 64})
    save_edit(root, ids[2], state="dropped")
    code, out = run("orchestrator", "status", "rebuild", "--only", "waiting")
    assert code == 0, out
    items = json.loads((root / "status" / "waiting.json").read_text())["items"]
    assert [i["number"] for i in items] == ["L-1", "L-4"]
    assert items[0] == {"number": "L-1", "request": ids[0], "kind": "lesson", "factory": FACTORY,
                        "short": "Doc edit to guidelines.md", "since": "2026-12-30T10:00:00Z", "unblocks": []}
    assert records.bad_values("waiting", {"skill": "0.1.0", "written_at": NOW, "items": items, "plan_prs": [],
                                          "pending_checks": [], "queued": []}) == []
