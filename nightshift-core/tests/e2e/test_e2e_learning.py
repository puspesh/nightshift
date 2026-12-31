"""S10 end to end: a lesson becomes a doc edit only with the owner's yes, from the packaged skill (learning,
acceptance check 8).

From the unpacked zip, on a project set up with ``/factory init`` and a development factory
(test_scenario.py), the factory keeps one reference doc of rules that its lead owns, listed in
context/INDEX.md by ``index build``. The lead tags a lesson from the owner's correction, the steward drafts a
doc edit with an L-number, the daily report shows it, the owner accepts by message, and ``lessons apply``
writes it and records ``doc-applied``. A correction to that applied rule goes the same way; a second edit is
rejected and nothing is written. A rule changed by hand after the accept is a mismatch: apply refuses it,
marks it ``redraft: true``, and the steward drafts it again. Ending the factory withdraws its open edit.
Every message id, rule and name is made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from e2e_support import Project, build_and_unpack, fm
from nslib import hashing, records
from test_scenario import init, new_factory

LEAD = "dev-lead"
DOC = "factories/dev/context/guidelines.md"
R1 = "- [R-1] Run tests before opening a pull request."
R2 = "- [R-2] Write a short summary at the top of every plan."
RULES = fm({"kind": "reference", "owner": LEAD, "read_by": ["dev-*"], "verified_against": "2026-12-01"},
           f"# Guidelines\n\n{R1}\n{R2}\n")


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    new_factory(p)
    doc = p.root / DOC
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(RULES)
    p.ok("steward", "index", "build")
    assert "`factories/dev/context/guidelines.md`" in (p.root / "context" / "INDEX.md").read_text()
    p.n_msg = 0
    return p


# --------------------------------------------------------------------------
# helpers


def message(p: Project) -> str:
    p.n_msg += 1
    return f"cmsg_01OwnerSays{p.n_msg:04d}"


def full(p: Project, kind: str) -> list:
    return [{**records.read(p.root / e["path"])[0], "id": e["id"]} for e in p.events(kind)]


def edit(p: Project, number_or_id: str) -> dict:
    for f in sorted((p.root / "lessons").glob("*/*.md")):
        fields = records.read(f)[0]
        if number_or_id in (fields.get("id"), fields.get("number")):
            return fields
    raise AssertionError(number_or_id)


def drafted(p: Project, text: str) -> dict:
    """The owner corrects the lead in chat; the lead tags the lesson, the steward drafts one doc edit."""
    lesson = p.ok(LEAD, "lesson", "add", body=fm({
        "factory": "dev", "origin": {"kind": "correction", "ref": message(p)}, "trust": "trusted", "text": text,
        "doc": DOC}))
    assert lesson["path"].startswith("lessons/inbox/")
    out = p.ok("steward", "lessons", "draft")
    [d] = out["drafted"]
    e = edit(p, d["id"])
    assert e["state"] == "open" and e["number"] == d["number"] and e["origins"] == [lesson["id"]]
    return e


def reported(p: Project, number: str, date: str) -> None:
    """The steward's daily report shows the edit with its exact old and new text."""
    out = p.ok("steward", "report", "daily", "--date", date)
    fields, body = records.read(p.root / out["path"])
    assert number in fields["shown"], fields
    assert number in body


def answer(p: Project, number: str, how: str):
    return p.run("orchestrator", "lessons", "answer", number, how, "--source", f"message:{message(p)}")


def doc_text(p: Project) -> str:
    return (p.root / DOC).read_text()


# --------------------------------------------------------------------------


def test_an_accepted_edit_is_applied_then_corrected_and_a_rejected_one_writes_nothing(running):
    p = running

    # 1. A lesson, a draft with its L-number, the report, the owner's accept and the owner of the doc's apply.
    first = drafted(p, "Run tests and the linter before opening a pull request.")
    n1 = first["number"]
    assert (first["action"], first["place"], first["old"]) == ("reword", "[R-1]", R1)
    assert p.run("orchestrator", "lessons", "answer", n1, "accept", "--source", "message:cmsg_01Early")[0] == 3
    reported(p, n1, "2026-12-30")  # only a number a posted report showed can be answered
    assert p.run(LEAD, "lessons", "apply", n1)[0] == 3  # open: nothing is applied before the owner's yes
    code, out = answer(p, n1, "accept")
    assert code == 0, out
    [accept] = full(p, "doc-edit")
    assert (accept["number"], accept["action"], accept["role"]) == (n1, "accepted", "orchestrator")
    assert accept["old_hash"] == hashing.digest(first["old"]) and accept["new_hash"] == hashing.digest(first["new"])
    applied = p.ok(LEAD, "lessons", "apply", n1)
    assert first["new"] in doc_text(p) and R1 not in doc_text(p) and R2 in doc_text(p)
    [ev] = full(p, "doc-applied")
    assert (ev["id"], ev["number"], ev["role"]) == (applied["event"], n1, LEAD)
    assert ev["hash"] == hashing.digest(doc_text(p))
    assert edit(p, n1)["state"] == "applied"

    # 2. A correction to the applied rule goes the same way, from the text now in the doc.
    second = drafted(p, "Run tests, the linter and the type check before opening a pull request.")
    n2 = second["number"]
    assert n2 != n1 and (second["action"], second["place"], second["old"]) == ("reword", "[R-1]", first["new"])
    reported(p, n2, "2026-12-31")
    assert answer(p, n2, "accept")[0] == 0
    p.ok(LEAD, "lessons", "apply", n2)
    assert second["new"] in doc_text(p) and first["new"] not in doc_text(p)
    assert [e["number"] for e in full(p, "doc-applied")] == [n1, n2]

    # 3. A second edit is rejected: its state mirrors the answer, and apply writes nothing.
    third = drafted(p, "Name each branch after its task.")
    n3 = third["number"]
    reported(p, n3, "2027-01-01")
    before = doc_text(p)
    assert answer(p, n3, "reject")[0] == 0
    assert edit(p, n3)["state"] == "rejected"
    code, out = p.run(LEAD, "lessons", "apply", n3)
    assert code == 3, out
    assert doc_text(p) == before
    assert [(e["number"], e["action"]) for e in full(p, "doc-edit")] == [(n1, "accepted"), (n2, "accepted"),
                                                                        (n3, "rejected")]
    assert [e["number"] for e in full(p, "doc-applied")] == [n1, n2]


def test_a_rule_changed_after_the_accept_is_redrafted_and_ending_the_factory_withdraws_the_edit(running):
    p = running
    first = drafted(p, "Run tests and the linter before opening a pull request.")
    n1 = first["number"]
    reported(p, n1, "2026-12-30")
    assert answer(p, n1, "accept")[0] == 0

    # Someone changes the rule by hand after the owner's accept: apply refuses and marks it for redraft.
    changed = "- [R-1] Run all tests before opening a pull request."
    (p.root / DOC).write_text(RULES.replace(R1, changed))
    before = doc_text(p)
    code, out = p.run(LEAD, "lessons", "apply", n1)
    assert code == 3, out
    assert doc_text(p) == before and full(p, "doc-applied") == []
    assert edit(p, n1)["redraft"] is True and edit(p, n1)["state"] == "accepted"

    # The steward drafts it again from the text now in the doc, under a new L-number, for a new answer.
    out = p.ok("steward", "lessons", "draft")
    [d] = out["drafted"]
    again = edit(p, d["id"])
    assert again["old"] == changed and again["origins"] == first["origins"] and again["number"] != n1
    assert again["state"] == "open"

    # Ending the factory withdraws its open edit, citing the end change, and mirrors the state.
    end = p.ok("orchestrator", "change", "propose", "--factory", "dev",
               body=fm({"command": "/factory dev end", "short": "End dev"}))
    p.validate(end["id"])
    if end["class"] == "loosen":
        p.approve_change(end)
    p.drive(end["id"], {})
    # Both of its pending edits go: the open redraft and the accepted one that was never applied.
    withdrawn = {w["request"]: w for w in full(p, "withdrawn") if w.get("request") in (again["id"], first["id"])}
    assert set(withdrawn) == {again["id"], first["id"]}, full(p, "withdrawn")
    for w in withdrawn.values():
        assert w["role"] == "orchestrator" and w["factory"] == "dev"
        assert w["source"] == {"kind": "file", "id": end["path"]} and w["hash"] == end["hash"]
    assert edit(p, again["id"])["state"] == edit(p, first["id"])["state"] == "withdrawn"
    assert Path(p.root / "archive").is_dir()
