"""lessons answer and lessons apply (plan learning v1, T5): acceptance check 5.

A made-up factory with one reference doc of rules. The steward drafts doc edits from lessons (``lessons draft``),
a made-up daily report shows their L-numbers, the orchestrator records the owner's typed answer and the doc's
owner applies it. Every refusal of the one-file limit has its own case. Everything here is made up.
"""

from __future__ import annotations

import json
import os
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
LATER = "2026-12-31T10:00:00Z"
FACTORY = "acme"
DOC = f"factories/{FACTORY}/context/guidelines.md"
RULES = ("---\nkind: reference\nowner: acme-lead\nverified_against: \"2026-12-01\"\n---\n\n# Guidelines\n\n"
         "- [R-1] Run tests before opening a pull request.\n"
         "- [R-2] Write a short summary at the top of every plan.\n")
INDEX = ("# Context index\n\n## Project\n\n| name | where | owner | kind | read_by | verified_against |\n"
         "|---|---|---|---|---|---|\n\n## Factory acme\n\n| name | where | owner | kind | read_by | verified_against |\n"
         "|---|---|---|---|---|---|\n| guidelines | `factories/acme/context/guidelines.md` | acme-lead | reference | "
         "all | 2026-12-01 |\n")
MSG = "msg_Owner0001"
RUN_ID = "reviewer-1-20261230T070000Z-q1w2"


@pytest.fixture
def root(ns_root, monkeypatch):
    monkeypatch.setattr(effective, "policy_hash", lambda root, factory=None: "a" * 64)
    (ns_root / "status").mkdir()
    agents = [{"role": "acme-lead", "kind": "lead", "factory": FACTORY, "thread": "cmsg_01Example", "model": "opus",
               "standing": True, "state": "running", "last_seen": NOW}]
    (ns_root / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": agents}))
    write(ns_root, DOC, RULES)
    write(ns_root, "context/INDEX.md", INDEX)
    run_file = ns_root / "factories" / FACTORY / "runs" / f"{RUN_ID}.md"
    run_file.parent.mkdir(parents=True)
    run_file.write_text(records.join_front_matter({"id": RUN_ID, "kind": "run-record"}, ""))
    return ns_root


def write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def run(root, capsys, tmp_path):
    def _run(role, *args, fields=None, now=NOW):
        argv = ["--root", str(root), "--now", now, "--role", role, *[str(a) for a in args]]
        if fields is not None:
            p = tmp_path / "in.md"
            p.write_text(records.join_front_matter(fields, ""))
            argv += ["--from", str(p)]
        code = ns.main(argv)
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    return _run


@pytest.fixture
def drafted(run, root):
    """drafted(text, kind="correction") -> the L-number of the one doc edit the steward drafts from that lesson."""
    count = iter(range(1, 1000))

    def _drafted(text, kind="correction", show=True):
        ref = f"msg_Example{next(count):04d}" if kind == "correction" else RUN_ID
        fields = {"factory": FACTORY, "origin": {"kind": kind, "ref": ref}, "trust": "trusted", "text": text,
                  "doc": DOC}
        code, out = run("acme-lead", "lesson", "add", fields=fields)
        assert code == 0, out
        code, out = run("steward", "lessons", "draft")
        assert code == 0, out
        [d] = out["drafted"]
        number = edit(root, d["id"])["number"]
        if show:
            shown(root, number)
        return number
    return _drafted


def shown(root, *numbers, day="2026-12-30"):
    """A posted daily report whose ``shown`` lists the numbers."""
    p = Path(root) / "reports" / f"{day}.md"
    old = records.read(p)[0].get("shown") if p.is_file() else []
    write(root, f"reports/{day}.md", records.join_front_matter({"shown": [*old, *numbers]}, "# Daily report\n"))


def path_of(root, number_or_id):
    for p in sorted(Path(root, "lessons").glob("*/*.md")):
        f = records.read(p)[0]
        if number_or_id in (f.get("id"), f.get("number")):
            return p
    raise AssertionError(number_or_id)


def edit(root, number_or_id):
    return records.read(path_of(root, number_or_id))[0]


def set_edit(root, which, **changes):
    p = path_of(root, which)
    fields, body = records.read(p)
    p.write_text(records.join_front_matter({**fields, **changes}, body))


def hand_edit(run, root, n, doc, doc_kind="reference", action="reword", old="- [R-1] Run tests before opening a "
              "pull request.", new="- [R-1] Run tests and the linter before opening a pull request.", place="[R-1]",
              factory=FACTORY):
    """A doc edit written straight to lessons/ (for docs the steward wouldn't draft), given its L-number and shown."""
    eid = f"steward-20261230T0900{n:02d}Z-de{n:02d}"
    fields = {"id": eid, "number": None, "factory": factory, "doc": doc, "doc_kind": doc_kind, "place": place,
              "action": action, "old": old, "new": new, "why": "made up", "origins": [f"acme-lead-20261230T08000{n % 10}Z-ls0{n % 10}"],
              "state": "open", "first_shown": None, "written_at": NOW, "role": "steward"}
    p = write(root, f"lessons/2026-12/{eid}.md", records.join_front_matter(fields, ""))
    code, out = run("steward", "number", "give", "L", "--for", eid, "--hash", hashing.digest_file(p))
    assert code == 0, out
    set_edit(root, eid, number=out["number"])
    shown(root, out["number"])
    return out["number"]


def answer(run, number, how="accept", *extra, source=MSG):
    return run("orchestrator", "lessons", "answer", number, how, "--source", source, *extra)


def accepted(run, number):
    code, out = answer(run, number)
    assert code == 0, out
    return out


def doc_text(root, rel=DOC):
    return (Path(root) / rel).read_text()


# ---- lessons answer -----------------------------------------------------------------------------------


def test_answer_writes_one_event_with_both_hashes_citing_the_owners_message(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    e = edit(root, n)
    out = accepted(run, n)
    [ev] = [x for x in ledger.events(root, kind="doc-edit")]
    assert ev["id"] == out["event"] and ev["number"] == n and ev["action"] == "accepted"
    assert ev["old_hash"] == hashing.digest(e["old"]) and ev["new_hash"] == hashing.digest(e["new"])
    assert ev["source"] == {"kind": "message", "id": MSG} and ev["role"] == "orchestrator"
    assert ev["factory"] == FACTORY
    assert edit(root, n)["state"] == "accepted"  # mirrored
    assert out["state"] == "accepted" and out["doc"] == DOC and out["doc_kind"] == "reference"
    assert out["next"].startswith("lessons apply")


def test_answer_takes_a_message_source_with_its_kind(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    assert answer(run, n, source=f"message:{MSG}")[0] == 0
    assert ledger.events(root, kind="doc-edit")[0]["source"] == {"kind": "message", "id": MSG}


@pytest.mark.parametrize("role", ["acme-lead", "steward", "reviewer-1"])
def test_only_the_orchestrator_answers(run, root, drafted, role):
    n = drafted("Run tests and the linter before opening a pull request.")
    assert run(role, "lessons", "answer", n, "accept", "--source", MSG)[0] == 3
    assert ledger.events(root, kind="doc-edit") == []


def test_answer_only_for_a_shown_number(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.", show=False)
    assert answer(run, n)[0] == 3
    assert answer(run, "L-99")[0] == 4  # never given
    assert answer(run, "412")[0] == 2  # not an L-number
    shown(root, n)
    assert answer(run, n)[0] == 0


@pytest.mark.parametrize("source", ["card:cmsg_01ExampleCard", "file:reports/2026-12-30.md", "the owner said so", ""])
def test_answer_cites_a_message_not_anything_else(run, root, drafted, source):
    n = drafted("Run tests and the linter before opening a pull request.")
    assert answer(run, n, source=source)[0] == 2
    assert edit(root, n)["state"] == "open"


def test_reject_mirrors_rejected_and_has_no_next_step(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    code, out = answer(run, n, "reject")
    assert code == 0 and out["state"] == "rejected" and "next" not in out
    assert ledger.events(root, kind="doc-edit")[0]["action"] == "rejected"
    assert edit(root, n)["state"] == "rejected"


def test_reword_records_the_owners_text_and_keeps_the_rule_id(run, root, drafted, tmp_path):
    n = drafted("Run tests and the linter before opening a pull request.")
    words = tmp_path / "words.txt"
    words.write_text("Run the whole test suite before opening a pull request.\n")
    code, out = answer(run, n, "reword", "--text", words)
    assert code == 0, out
    new = "- [R-1] Run the whole test suite before opening a pull request."
    [ev] = ledger.events(root, kind="doc-edit")
    assert ev["action"] == "reworded" and ev["new_hash"] == hashing.digest(new)
    e = edit(root, n)
    assert e["state"] == "accepted" and e["new"] == new
    assert run("acme-lead", "lessons", "apply", n)[0] == 0
    assert new + "\n" in doc_text(root)


def test_reword_needs_text_and_only_reword_takes_it(run, root, drafted, tmp_path):
    n = drafted("Run tests and the linter before opening a pull request.")
    words = tmp_path / "words.txt"
    words.write_text("Other words.\n")
    assert answer(run, n, "reword")[0] == 2
    assert answer(run, n, "accept", "--text", words)[0] == 2
    assert answer(run, n, "maybe")[0] == 2
    words.write_text("   \n")
    assert answer(run, n, "reword", "--text", words)[0] == 2
    assert ledger.events(root, kind="doc-edit") == [] and edit(root, n)["state"] == "open"


def test_a_retire_is_accepted_or_rejected_not_reworded(run, root, tmp_path):
    n = hand_edit(run, root, 1, DOC, action="retire", place="[R-2]",
                  old="- [R-2] Write a short summary at the top of every plan.", new=None)
    words = tmp_path / "words.txt"
    words.write_text("Something else.\n")
    assert answer(run, n, "reword", "--text", words)[0] == 2
    accepted(run, n)
    assert ledger.events(root, kind="doc-edit")[0]["new_hash"] == hashing.digest("")
    assert run("acme-lead", "lessons", "apply", n)[0] == 0
    assert "[R-2]" not in doc_text(root) and "[R-1]" in doc_text(root)


def test_an_edit_is_answered_once(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    accepted(run, n)
    assert answer(run, n, "reject")[0] == 3
    assert len(ledger.events(root, kind="doc-edit")) == 1


@pytest.mark.parametrize("state", ["dropped", "withdrawn", "applied"])
def test_answer_refuses_an_edit_that_isnt_open(run, root, drafted, state):
    n = drafted("Run tests and the linter before opening a pull request.")
    set_edit(root, n, state=state)
    assert answer(run, n)[0] == 3


# ---- lessons apply ------------------------------------------------------------------------------------


def test_apply_replaces_the_exact_old_text_and_copies_the_doc_to_the_ledger(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    accepted(run, n)
    before = doc_text(root)
    code, out = run("acme-lead", "lessons", "apply", n, now=LATER)
    assert code == 0, out
    after = doc_text(root)
    assert after.replace("2026-12-31", "2026-12-01") == before.replace(
        "- [R-1] Run tests before opening a pull request.",
        "- [R-1] Run tests and the linter before opening a pull request.")
    fields, _ = records.read(root / DOC)
    assert fields["verified_against"] == "2026-12-31" and fields["owner"] == "acme-lead"
    [ev] = ledger.events(root, kind="doc-applied")
    assert ev["id"] == out["event"] and ev["number"] == n and ev["edit"] == edit(root, n)["id"]
    assert ev["source"] == {"kind": "file", "id": DOC} and ev["role"] == "acme-lead"
    assert ev["hash"] == hashing.digest(after)
    event_file = next(Path(root, "ledger").rglob(f"{ev['id']}.md"))
    assert records.read(event_file)[1] == after  # the approved version, copied to the ledger
    assert edit(root, n)["state"] == "applied"
    assert run("acme-lead", "lessons", "apply", n)[0] == 3  # once


def test_apply_adds_a_new_rule_after_its_place(run, root, drafted):
    n = drafted("Name each branch after its task.")
    e = edit(root, n)
    assert e["action"] == "add"
    accepted(run, n)
    assert run("acme-lead", "lessons", "apply", n)[0] == 0
    lines = doc_text(root).splitlines()
    assert lines[lines.index("- [R-2] Write a short summary at the top of every plan.") + 1] == e["new"]


def test_apply_exits_3_for_an_open_edit(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    before = doc_text(root)
    assert run("acme-lead", "lessons", "apply", n)[0] == 3
    assert doc_text(root) == before and ledger.events(root, kind="doc-applied") == []


def test_apply_exits_3_for_a_rejected_edit(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    assert answer(run, n, "reject")[0] == 0
    set_edit(root, n, state="accepted")  # even a mirror changed by hand: the ledger answer decides
    assert run("acme-lead", "lessons", "apply", n)[0] == 3
    assert ledger.events(root, kind="doc-applied") == []


def test_apply_exits_3_for_a_dropped_edit(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    set_edit(root, n, state="dropped")
    assert run("acme-lead", "lessons", "apply", n)[0] == 3


def test_apply_exits_3_when_the_text_differs_from_the_accepted_hash(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    accepted(run, n)
    before = doc_text(root)
    set_edit(root, n, new="- [R-1] Never run tests.")  # changed after the accept
    assert run("acme-lead", "lessons", "apply", n)[0] == 3
    assert doc_text(root) == before and ledger.events(root, kind="doc-applied") == []


def test_a_mismatch_exits_3_marks_the_edit_for_redraft_and_draft_redrafts_it(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    accepted(run, n)
    write(root, DOC, RULES.replace("Run tests before", "Run all tests before"))  # someone changed the rule
    before = doc_text(root)
    assert run("acme-lead", "lessons", "apply", n)[0] == 3
    assert doc_text(root) == before and edit(root, n)["redraft"] is True
    assert edit(root, n)["state"] == "accepted"
    code, out = run("steward", "lessons", "draft")
    assert code == 0, out
    [d] = out["drafted"]
    again = edit(root, d["id"])
    assert again["old"] == "- [R-1] Run all tests before opening a pull request."
    assert again["origins"] == edit(root, n)["origins"] and again["number"] != n


def test_only_the_docs_owner_applies(run, root, drafted):
    n = drafted("Run tests and the linter before opening a pull request.")
    accepted(run, n)
    for role in ("orchestrator", "steward", "reviewer-1"):
        assert run(role, "lessons", "apply", n)[0] == 3
    assert edit(root, n)["state"] == "accepted"


@pytest.mark.parametrize("doc,kind", [("principles.md", "principles"), ("POLICY.md", "policy"),
                                      (f"factories/{FACTORY}/context/rules.md", "policy")])
def test_apply_refuses_principles_and_policy_docs(run, root, doc, kind):
    write(root, doc, RULES.replace("kind: reference", f"kind: {kind}"))
    n = hand_edit(run, root, 1, doc, doc_kind=kind)
    out = accepted(run, n)
    assert "change" in out["next"] and "card" in out["next"]
    assert run("acme-lead", "lessons", "apply", n)[0] == 3
    assert doc_text(root, doc) == RULES.replace("kind: reference", f"kind: {kind}")


def test_apply_refuses_a_doc_whose_own_kind_is_policy(run, root):
    doc = f"factories/{FACTORY}/context/rules.md"
    write(root, doc, RULES.replace("kind: reference", "kind: policy"))
    write(root, "context/INDEX.md", INDEX + f"| rules | `{doc}` | acme-lead | reference | all | 2026-12-01 |\n")
    n = hand_edit(run, root, 1, doc)  # the edit says reference, the doc says policy
    accepted(run, n)
    assert run("acme-lead", "lessons", "apply", n)[0] == 3


def _limit_case(root, case, tmp_path):
    """The doc an edit names for each refusal of the one-file limit, laid out on disk."""
    if case == "repo":
        return "repo:docs/guide.md"
    if case == "absolute":
        return str(root / DOC)
    if case == "dotdot":
        return f"factories/{FACTORY}/context/../context/guidelines.md"
    if case == "symlink":
        outside = tmp_path / "outside.md"
        outside.write_text(RULES)
        link = root / "factories" / FACTORY / "context" / "linked.md"
        os.symlink(outside, link)
        return f"factories/{FACTORY}/context/linked.md"
    if case == "symlinked-folder":
        outside = tmp_path / "elsewhere"
        outside.mkdir()
        (outside / "guidelines.md").write_text(RULES)
        os.symlink(outside, root / "factories" / FACTORY / "context" / "more")
        return f"factories/{FACTORY}/context/more/guidelines.md"
    rel = {"ledger": "ledger/2026-12/notes.md", "agents": "agents/acme-lead/state.md",
           "tasks": f"factories/{FACTORY}/tasks/notes.md", "not-context": f"factories/{FACTORY}/notes.md",
           "other-factory": "factories/other/context/guidelines.md",
           "not-in-index": f"factories/{FACTORY}/context/unlisted.md"}[case]
    write(root, rel, RULES)
    return rel


@pytest.mark.parametrize("case", ["repo", "absolute", "dotdot", "symlink", "symlinked-folder", "ledger", "agents",
                                  "tasks", "not-context", "other-factory", "not-in-index"])
def test_apply_writes_only_a_listed_reference_context_doc(run, root, tmp_path, case):
    doc = _limit_case(root, case, tmp_path)
    if case in ("symlink", "symlinked-folder", "ledger", "agents", "tasks", "not-context", "other-factory"):
        # listed in the index, so the refusal is the path's own
        write(root, "context/INDEX.md", doc_text(root, "context/INDEX.md")
              + f"| x | `{doc}` | acme-lead | reference | all | 2026-12-01 |\n")
    n = hand_edit(run, root, 1, doc)
    accepted(run, n)
    code, out = run("acme-lead", "lessons", "apply", n)
    assert code == 3, out
    assert ledger.events(root, kind="doc-applied") == [] and edit(root, n)["state"] == "accepted"
    for p in [tmp_path / "outside.md", tmp_path / "elsewhere" / "guidelines.md"]:
        if p.exists():
            assert p.read_text() == RULES


def test_ledger_append_refuses_doc_applied(run, root):
    code, out = run("acme-lead", "ledger", "append", "doc-applied", "--source", f"file:{DOC}", "--hash", "a" * 64,
                    "--set", "number=L-1", "--set", "edit=steward-20261230T090001Z-de01")
    assert code == 3, out
    assert "lessons apply" in out["error"]["message"]
    assert ledger.events(root, kind="doc-applied") == []


# ---- a principles edit goes through change propose ----------------------------------------------------


def test_a_principles_edit_goes_through_change_propose_and_applies_after_approval(tmp_path):
    sys.path.insert(0, str(CORE / "tests" / "apply"))
    from apply_helpers import approve, block, drive, nightshift_yaml, ok, run as ns_run, validate, write as put

    principles = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n"
    files = tmp_path / "project-files"
    files.mkdir()
    (files / "principles.md").write_text(principles)
    root = files / "nightshift"
    body = put(tmp_path / "init.md", {"short": "Set up nightshift"},
               block("nightshift.yaml", nightshift_yaml()) + "\n" + block("principles.md", principles))
    out = ok(root, "orchestrator", "init", "--from", body)
    validate(root, out["change"])
    approve(root, out["change"], out["hash"])
    drive(root, out["change"])

    old, new = "| P1 | Keep it simple. |", "| P1 | Keep it simple: the smallest change that works. |"
    eid = "steward-20261230T090001Z-de01"
    edit_path = put(root / "lessons" / "2026-12" / f"{eid}.md", {
        "id": eid, "number": None, "factory": None, "doc": "principles.md", "doc_kind": "principles",
        "place": "P1", "action": "reword", "old": old, "new": new, "why": "made up",
        "origins": ["orchestrator-20261230T080000Z-ls01"], "state": "open", "first_shown": None,
        "written_at": "2026-12-30T09:00:01Z", "role": "steward"})
    number = ok(root, "steward", "number", "give", "L", "--for", eid, "--hash", hashing.digest_file(edit_path))["number"]
    put(root / "reports" / "2026-12-30.md", {"shown": [number]}, "# Daily report\n")

    answered = ok(root, "orchestrator", "lessons", "answer", number, "accept", "--source", MSG)
    assert "change" in answered["next"]
    assert ns_run(root, "orchestrator", "lessons", "apply", number)[0] == 3  # never by lessons apply
    accept_event = answered["event"]
    [ev] = [e for e in ledger.events(root, kind="doc-edit") if e["id"] == accept_event]

    # The change carries the accepted text, citing the accept event; its file's hash holds the same new_hash text.
    changed = principles.replace(old, new)
    assert hashing.digest(new) == ev["new_hash"] and new in changed
    req = put(tmp_path / "principles-change.md",
              {"command": f"/factory change principles.md per {number}", "short": f"Principles edit {number}",
               "why": f"the owner accepted {number} (ledger {accept_event})"},
              block("principles.md", changed))
    prop = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert validate(root, prop["id"])[0] == 0
    code, _ = ns_run(root, "orchestrator", "change", "apply", prop["id"])
    assert code != 0  # waits for the owner's approval on a card
    assert (root / "principles.md").read_text() == principles
    approve(root, prop["id"], prop["hash"])
    drive(root, prop["id"])
    assert (root / "principles.md").read_text() == changed
