"""learning T1: the lesson, doc edit and seen.json records, the doc-edit ledger kind and their docs.

The spec's "Learning every day": nothing becomes a rule until the owner has read it, and no reply
means no change. Each schema's examples validate (docs/formats.md, "Checking a record"), the cases
the schemas must refuse are refused, writers are the ones the spec names (the steward gives
L-numbers, decision D1; only the orchestrator records the owner's answer), and docs/formats.md and
docs/cli.md describe the records and the commands.
"""
import copy
import json
import re
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
FORMATS = (ROOT / "docs" / "formats.md").read_text()
CLI = (ROOT / "docs" / "cli.md").read_text()


def load(name):
    return json.loads((SCHEMAS / f"{name}.json").read_text())


@pytest.fixture(scope="module")
def registry():
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    return referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])


def validator(registry, name):
    s = load(name)
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry)


def ok(v, record):
    return not list(v.iter_errors(record))


@pytest.mark.parametrize("name", ["lesson", "doc-edit", "seen"])
def test_examples_validate(registry, name):
    v, s = validator(registry, name), load(name)
    assert s["examples"]
    for ex in s["examples"]:
        v.validate(ex)


def test_paths_and_writers():
    assert (load("lesson")["x-path"], load("lesson")["x-writer"]) == ("lessons/inbox/<id>.md", "a lead, the orchestrator or the steward")
    assert (load("doc-edit")["x-path"], load("doc-edit")["x-writer"]) == ("lessons/<yyyy-mm>/<id>.md", "the steward")
    assert (load("seen")["x-path"], load("seen")["x-writer"]) == ("lessons/seen.json", "the steward")


# --- lesson ----------------------------------------------------------------------------------------

REFS = {
    "correction": ("cmsg_ExampleMessage0009", "not a message id!"),
    "rejected-approval": ("orchestrator-20261230T010000Z-ab12", "R-12"),
    "review-finding": ("reviewer-1-20261230T070000Z-q1w2", "PR 12"),
    "incident": ("site-down", "Site Down!"),
    "decision": ("D3", "decision three"),
}


@pytest.mark.parametrize("kind", sorted(REFS))
def test_each_origin_kind_checks_its_ref(registry, kind):
    v = validator(registry, "lesson")
    ex = copy.deepcopy(load("lesson")["examples"][0])
    good, bad = REFS[kind]
    ex["origin"] = {"kind": kind, "ref": good}
    assert ok(v, ex)
    ex["origin"]["ref"] = bad
    assert not ok(v, ex)


def test_lesson_needs_an_origin_and_a_known_kind(registry):
    v = validator(registry, "lesson")
    ex = copy.deepcopy(load("lesson")["examples"][0])
    assert set(load("lesson")["required"]) >= {"origin", "trust", "text", "role", "factory"}
    assert not ok(v, {k: x for k, x in ex.items() if k != "origin"})
    assert not ok(v, dict(ex, origin={"kind": "hunch", "ref": "x"}))
    assert not ok(v, dict(ex, trust="mostly"))
    assert ok(v, dict(ex, origin={"kind": "decision", "ref": "learning/v1/D1"}))


# --- doc edit --------------------------------------------------------------------------------------

def test_doc_edit_is_the_stewards_and_one_exact_edit(registry):
    v = validator(registry, "doc-edit")
    ex = copy.deepcopy(load("doc-edit")["examples"][0])
    assert not ok(v, dict(ex, role="orchestrator"))
    assert not ok(v, dict(ex, number="R-12"))
    assert not ok(v, dict(ex, doc_kind="guideline"))
    assert not ok(v, dict(ex, state="reworded"))  # a reword is accepted with the owner's text in new
    assert not ok(v, dict(ex, origins=[]))
    for action, old, new, good in [("add", None, "x", True), ("add", "x", "x", False),
                                   ("retire", "x", None, True), ("retire", "x", "y", False),
                                   ("reword", "x", "y", True), ("reword", None, "y", False),
                                   ("merge", "x", None, False)]:
        assert ok(v, dict(ex, action=action, old=old, new=new)) is good, (action, old, new)


def test_doc_edit_states_and_kinds_are_the_designs():
    p = load("doc-edit")["properties"]
    assert p["state"]["enum"] == ["open", "accepted", "rejected", "dropped", "applied"]
    assert p["doc_kind"]["enum"] == ["reference", "repo", "principles", "policy"]
    assert p["action"]["enum"] == ["add", "reword", "merge", "retire"]


def test_seen_counts_sightings_per_place(registry):
    v = validator(registry, "seen")
    ex = copy.deepcopy(load("seen")["examples"][0])
    assert not ok(v, {"places": [dict(ex["places"][0], sightings=0)]})
    assert not ok(v, {"places": [{k: x for k, x in ex["places"][0].items() if k != "last_seen"}]})


# --- ledger events ---------------------------------------------------------------------------------

def events(kind):
    return [e for e in load("ledger-event")["examples"] if e["kind"] == kind]


def test_doc_edit_event_is_the_orchestrators_citing_the_owners_message(registry):
    v = validator(registry, "ledger-event")
    assert "doc-edit" in load("ledger-event")["properties"]["kind"]["enum"]
    ev = copy.deepcopy(events("doc-edit")[0])
    v.validate(ev)
    assert not ok(v, dict(ev, role="steward"))
    assert not ok(v, dict(ev, source={"kind": "ledger", "id": "coder-1-20261230T010000Z-ab12"}))
    assert not ok(v, dict(ev, number="R-12"))
    assert not ok(v, dict(ev, action="applied"))
    for missing in ("number", "action", "old_hash", "new_hash"):
        assert not ok(v, {k: x for k, x in ev.items() if k != missing}), missing
    for action in ("accepted", "rejected", "reworded"):
        assert ok(v, dict(ev, action=action))


def test_the_steward_gives_l_numbers_in_an_asked_event(registry):
    v = validator(registry, "ledger-event")
    asked = [e for e in events("asked") if e["number"].startswith("L-")]
    assert asked and asked[0]["role"] == "steward"
    v.validate(asked[0])


# --- docs ------------------------------------------------------------------------------------------

def test_formats_md_describes_the_records_and_writers():
    for row in ("| Lesson | `lessons/inbox/<id>.md` |", "| Doc edit | `lessons/<yyyy-mm>/<id>.md` | the steward",
                "| Sightings | `lessons/seen.json` | the steward"):
        assert row in FORMATS
    asked = next(l for l in FORMATS.splitlines() if l.startswith("| `asked` |"))
    assert "the steward, when it gives out an L-number" in asked
    doc_edit = next(l for l in FORMATS.splitlines() if l.startswith("| `doc-edit` |"))
    assert "the orchestrator" in doc_edit and "the owner's own message" in doc_edit
    learning = FORMATS.split("## Learning")[1].split("\n## ")[0]
    assert "no reply means no change" in learning and "never a rule" in learning
    assert "`L-` (doc edits) comes with stage 2" not in FORMATS


def test_cli_md_gives_the_commands_their_writers_and_exit_9_for_t3_t5():
    row = next(l for l in CLI.splitlines() if l.startswith("| `lesson add`"))
    assert "`lessons draft`, `answer` and `apply` exit 9 until they are built" in row
    section = CLI.split("### lesson and lessons (S10)")[1].split("\n### ")[0]
    for cmd, writer in [("lesson add --from FILE", "a lead, the orchestrator"), ("lessons draft", "steward"),
                        ("lessons answer L-n", "orchestrator"), ("lessons apply L-n", "the doc's owner")]:
        part = section.split("`" + cmd)[1].split("\n\n")[0]
        assert part.splitlines()[1].startswith("Writer: " + writer), cmd
    assert "The `lessons` commands (draft, answer, apply) exit 9 until learning T3 and T5 build them" in section
    give_l = CLI.split("`number give L --for DOC_EDIT_ID --hash H`")[1].split("\n\n")[0]
    assert "Writer: steward" in give_l and "Exits 9" not in give_l
    assert "`doc-edit` through `lessons answer`" in CLI


def test_no_vendor_or_project_names():
    text = "".join((SCHEMAS / f"{n}.json").read_text() for n in ("lesson", "doc-edit", "seen"))
    assert not re.search(r"(?i)puspesh|github|vercel|claude\.ai|slack|linear\b", text)
