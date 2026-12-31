"""lessons draft (plan learning v1, T3): acceptance check 3.

Each test lays out a made-up factory with one context doc of rules, writes lessons with ``lesson add``
and runs ``lessons draft`` as the steward, in-process, with a stand-in policy hash.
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
from nslib import effective, ledger, records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"
FACTORY = "acme"
DOC = f"factories/{FACTORY}/context/guidelines.md"
RULES = ("---\nkind: reference\nowner: acme-lead\n---\n\n# Guidelines\n\n"
         "- [R-1] Run tests before opening a pull request.\n"
         "- [R-2] Write a short summary at the top of every plan.\n")
RUN_ID = "reviewer-1-20261230T070000Z-q1w2"


@pytest.fixture
def root(ns_root, monkeypatch):
    monkeypatch.setattr(effective, "policy_hash", lambda root, factory=None: "a" * 64)
    (ns_root / "status").mkdir()
    agents = [{"role": "acme-lead", "kind": "lead", "factory": FACTORY, "thread": "cmsg_01Example", "model": "opus",
               "standing": True, "state": "running", "last_seen": NOW}]
    (ns_root / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": agents}))
    write_doc(ns_root, DOC, RULES)
    run_file = ns_root / "factories" / FACTORY / "runs" / f"{RUN_ID}.md"
    run_file.parent.mkdir(parents=True)
    run_file.write_text(records.join_front_matter({"id": RUN_ID, "kind": "run-record"}, ""))
    return ns_root


def write_doc(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


@pytest.fixture
def run(root, capsys, tmp_path):
    def _run(role, *args, fields=None, now=NOW):
        argv = ["--root", str(root), "--now", now, "--role", role, *args]
        if fields is not None:
            p = tmp_path / "in.md"
            p.write_text(records.join_front_matter(fields, ""))
            argv += ["--from", str(p)]
        code = ns.main(argv)
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    return _run


@pytest.fixture
def add(run):
    """add(text, kind="correction", ref=None, **over) -> lesson id, written by the lead."""
    count = iter(range(1, 1000))

    def _add(text, kind="correction", ref=None, role="acme-lead", now=NOW, **over):
        ref = ref or (f"msg_Example{next(count):04d}" if kind == "correction" else RUN_ID)
        fields = {"factory": FACTORY, "origin": {"kind": kind, "ref": ref}, "trust": "trusted", "text": text,
                  "doc": DOC, **over}
        code, out = run(role, "lesson", "add", fields=fields, now=now)
        assert code == 0, out
        return out["id"]
    return _add


def draft(run, *extra, now=NOW):
    code, out = run("steward", "lessons", "draft", *extra, now=now)
    assert code == 0, out
    return out


def edit(root, eid):
    return records.read(next(Path(root, "lessons").glob(f"*/{eid}.md")))[0]


def set_state(root, eid, state):
    path = next(Path(root, "lessons").glob(f"*/{eid}.md"))
    fields, body = records.read(path)
    path.write_text(records.join_front_matter({**fields, "state": state}, body))


def seen(root):
    return json.loads((Path(root) / "lessons" / "seen.json").read_text())["places"]


# --------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["acme-lead", "orchestrator", "reviewer-1"])
def test_only_the_steward_drafts(run, role):
    assert run(role, "lessons", "draft")[0] == 3


def test_an_unknown_factory(run):
    assert run("steward", "lessons", "draft", "--factory", "nowhere")[0] == 4


def test_drops_missing_origin_untrusted_one_off_and_duplicate(run, root, add):
    missing = add("Run tests before opening a pull request, always.", kind="rejected-approval",
                  ref="orchestrator-20261230T080000Z-ap01")
    untrusted = add("Run the linter before opening a pull request.", trust="untrusted")
    one_off = add("Write the plan summary at the top.", kind="review-finding")
    first = add("Run the linter before opening a pull request.", ref="msg_Same0001")
    dup = add("Run the linter before opening a pull request.", ref="msg_Same0001", now="2026-12-30T10:00:01Z")
    out = draft(run)
    why = {d["lesson"]: d["why"] for d in out["dropped"]}
    assert "doesn't exist" in why[missing]
    assert why[untrusted].startswith("untrusted")
    assert why[one_off].startswith("one-off")
    assert why[dup] == f"duplicate of {first}"
    assert [d["action"] for d in out["drafted"]] == ["reword"]  # only the first correction is drafted
    assert edit(root, out["drafted"][0]["id"])["origins"] == [first]


def test_a_one_off_is_drafted_when_its_place_is_seen_again(run, root, add):
    a = add("Write the plan summary at the top, in one line.", kind="review-finding")
    assert draft(run)["drafted"] == []
    other = "reviewer-1-20261230T080000Z-q3w4"  # a second review run: the same lesson from one run is a duplicate
    (root / "factories" / FACTORY / "runs" / f"{other}.md").write_text(
        records.join_front_matter({"id": other, "kind": "run-record"}, ""))
    b = add("Write a one line summary at the top of the plan.", kind="review-finding", ref=other)
    out = draft(run)
    [d] = out["drafted"]
    assert d["place"] == "[R-2]" and sorted(edit(root, d["id"])["origins"]) == sorted([a, b])


def test_rewords_a_matching_rule_rather_than_adding(run, root, add):
    lid = add("Run tests and the linter before opening a pull request.")
    [d] = draft(run)["drafted"]
    e = edit(root, d["id"])
    assert (e["action"], e["place"]) == ("reword", "[R-1]")
    assert e["old"] == "- [R-1] Run tests before opening a pull request."
    assert e["new"] == "- [R-1] Run tests and the linter before opening a pull request."
    assert e["state"] == "open" and e["first_shown"] is None and e["doc"] == DOC and e["origins"] == [lid]
    assert e["doc_kind"] == "reference" and e["factory"] == FACTORY
    assert records.missing_fields("doc-edit", e) == [] and records.bad_values("doc-edit", e) == []


def test_adds_a_rule_no_rule_matches_one_place_per_edit(run, root, add):
    add("Name each branch after its task.")
    add("Keep every commit message under seventy characters.")
    out = draft(run)
    edits = [edit(root, d["id"]) for d in out["drafted"]]
    assert [(e["action"], e["place"], e["old"]) for e in edits] == [("add", "[R-2]", None), ("add", "[R-2]", None)]
    # one rule per edit, each with its own new id after the doc's last rule
    news = sorted(e["new"] for e in edits)
    assert [n[:8] for n in news] == ["- [R-3] ", "- [R-4] "]  # lessons of one second come in id order
    assert {n[8:] for n in news} == {"Name each branch after its task.", "Keep every commit message under seventy characters."}


def test_proposes_retiring_a_rule_unseen_for_90_days(run, root, add):
    then = "2026-09-01T10:00:00Z"
    old = add("Write a short summary at the top of every plan, please.", kind="review-finding", now=then)
    add("Every plan starts with a short summary at the top.", kind="review-finding", now=then)
    first = draft(run, now=then)["drafted"]
    assert [d["place"] for d in first] == ["[R-2]"]
    # the owner rejected it; 90 days later with no new sighting, R-2 is proposed for retiring
    path = next(Path(root, "lessons").glob(f"*/{first[0]['id']}.md"))
    fields, body = records.read(path)
    path.write_text(records.join_front_matter({**fields, "state": "rejected"}, body))
    out = draft(run, now="2026-12-30T10:00:00Z")
    [d] = out["drafted"]
    e = edit(root, d["id"])
    assert (e["action"], e["place"], e["new"]) == ("retire", "[R-2]", None)
    assert e["old"] == "- [R-2] Write a short summary at the top of every plan." and old in e["origins"]
    assert draft(run)["drafted"] == []  # one open retire edit, not a second


def test_flags_two_conflicting_rules(run, root):
    write_doc(root, DOC, RULES + "- [R-3] Squash commits when merging a pull request.\n"
                                 "- [R-4] Never squash commits when merging a pull request.\n")
    (root / "lessons").mkdir()
    (root / "lessons" / "seen.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "places": [
        {"doc": DOC, "place": "[R-3]", "sightings": 1, "first_seen": NOW, "last_seen": NOW,
         "lessons": ["acme-lead-20261230T090000Z-zz01"]}]}))
    out = draft(run)
    assert out["flags"] == [{"doc": DOC, "places": ["[R-3]", "[R-4]"],
                             "why": "the two rules seem to say opposite things"}]


def test_sightings_only_in_seen_json(run, root, add):
    before = (root / DOC).read_bytes()
    a = add("Run tests and the linter before opening a pull request.")
    draft(run)
    assert (root / DOC).read_bytes() == before
    [place] = seen(root)
    assert (place["doc"], place["place"], place["sightings"], place["lessons"]) == (DOC, "[R-1]", 1, [a])
    draft(run)
    assert seen(root)[0]["sightings"] == 1  # a rerun never counts the same lesson twice
    assert records.bad_values("seen", json.loads((root / "lessons" / "seen.json").read_text())) == []


def test_each_draft_gets_one_l_number(run, root, add):
    add("Run tests and the linter before opening a pull request.")
    add("Name each branch after its task.")
    out = draft(run)
    asked = ledger.events(root, kind="asked")
    assert sorted(e["number"] for e in asked) == ["L-1", "L-2"]
    for d in out["drafted"]:
        e = edit(root, d["id"])
        [ev] = [a for a in asked if a["request"] == d["id"]]
        assert ev["number"] == e["number"] == d["number"] and ev["role"] == "steward"
    assert draft(run)["drafted"] == [] and len(ledger.events(root, kind="asked")) == 2


def test_doc_kind_from_the_doc(run, root, add):
    policy = f"factories/{FACTORY}/context/review-rules.md"
    write_doc(root, policy, "---\nkind: policy\n---\n\n# Review\n\n- [R-1] Review every pull request twice.\n")
    write_doc(root, "principles.md", "# Principles\n\n- [R-1] Keep it simple.\n")
    add("Review every pull request twice, by two models.", doc=policy)
    add("Keep it simple, and say why.", doc="principles.md", factory=None, role="orchestrator")
    kinds = {edit(root, d["id"])["doc"]: edit(root, d["id"])["doc_kind"] for d in draft(run)["drafted"]}
    assert kinds == {policy: "policy", "principles.md": "principles"}


def test_no_edit_to_a_doc_that_doesnt_exist(run, root, add):
    lid = add("Run the linter.", doc=f"factories/{FACTORY}/context/missing.md")
    out = draft(run)
    assert out["drafted"] == [] and "no doc here" in out["dropped"][0]["why"] and out["dropped"][0]["lesson"] == lid


def test_a_rejected_edit_comes_back_only_with_a_new_origin(run, root, add):
    add("Run tests and the linter before opening a pull request.", ref="msg_First0001")
    [d] = draft(run)["drafted"]
    path = next(Path(root, "lessons").glob(f"*/{d['id']}.md"))
    fields, body = records.read(path)
    path.write_text(records.join_front_matter({**fields, "state": "rejected"}, body))
    again = add("Run tests and the linter before a pull request.", ref="msg_First0001")
    out = draft(run)
    assert out["drafted"] == [] and out["dropped"] == [
        {"lesson": again, "why": "its origin is behind a rejected edit, which comes back only with a new origin"}]
    add("Run the linter and tests before opening a pull request.", ref="msg_Second0001")
    assert [x["place"] for x in draft(run)["drafted"]] == ["[R-1]"]


def test_factory_option_drafts_only_that_factory(run, root, add):
    add("Run tests and the linter before opening a pull request.")
    assert draft(run, "--factory", FACTORY)["drafted"]
    (root / "factories" / "other").mkdir()
    out = draft(run, "--factory", "other")
    assert (out["drafted"], out["dropped"], out["flags"]) == ([], [], [])


def test_the_steward_run_drafts_before_the_daily_report(run, root, add):
    (root / "nightshift.yaml").write_text(records.dump_yaml({
        "skill": "nightshift-core 0.1", "time_zone": "UTC", "services": {}, "threads_max": 6, "factories": []}))
    add("Run tests and the linter before opening a pull request.")
    code, out = run("steward", "steward", "run")
    assert code == 0, out
    [d] = out["lessons"]["drafted"]
    assert d["place"] == "[R-1]" and d["number"] == "L-1"


def test_a_rejected_retire_comes_back_only_after_a_new_sighting(run, root, add):
    then = "2026-09-01T10:00:00Z"
    add("Write a short summary at the top of every plan, please.", kind="review-finding", now=then)
    add("Every plan starts with a short summary at the top.", kind="review-finding", now=then)
    [first] = draft(run, now=then)["drafted"]
    set_state(root, first["id"], "rejected")
    [retire] = draft(run, now="2026-12-30T10:00:00Z")["drafted"]
    assert retire["action"] == "retire" and retire["number"] == "L-2"
    for state in ("rejected", "accepted", "dropped"):
        set_state(root, retire["id"], state)
        assert draft(run, now="2026-12-31T10:00:00Z")["drafted"] == [], state  # no new L-number the next day
    assert len(ledger.events(root, kind="asked")) == 2


def test_a_decision_origin_is_found_in_its_plan_version_folder(run, root, add):
    plan = root / "factories" / FACTORY / "plans" / "launch-post" / "v1" / "decisions.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Decisions\n\n## D2: who writes the summary\n\n- choice: the lead\n")
    named = add("Run tests and the linter before opening a pull request.", kind="decision", ref="launch-post/v1/D2")
    bare = add("Run tests and the linter before opening a pull request, always.", kind="decision", ref="D2")
    wrong = add("Name each branch after its task.", kind="decision", ref="launch-post/v2/D2")
    out = draft(run)
    why = {d["lesson"]: d["why"] for d in out["dropped"]}
    assert named not in why and "doesn't exist" in why[wrong]
    assert bare not in why or not why[bare].startswith("its origin")  # found too; may be a duplicate or one-off
