"""Proposal duplicates by content (plan steward-full v2, decision D2; acceptance check 5).

The duplicate key is the candidate's kind, its origin without a line number and its text hash, the text
trimmed. An earlier proposal with that key blocks while open, for ever once rejected, and once taken while
the factory's run for it has no result or isn't written yet; once that run has a result, it may be filed
again. Every value is made up.
"""
from steward_support import POLICY, code_host, event
from test_proposals import FakeSearch, filed, line, run, take

import pytest

from nslib import records

LATER = "2026-12-30T09:00:00Z"
RUN = "dev-lead-20261230T080000Z-ab12"


@pytest.fixture
def quiet(project):
    code_host(project, [])
    return project


def run_record(root, intake, result=None, rid=RUN):
    fields = {"id": rid, "role": "dev-lead", "factory": "dev", "policy_hash": POLICY,
              "trigger": {"kind": "proposal", "intake": intake, "at": "2026-12-30T08:00:00Z"},
              "timeline": [], "decisions": [], "ledger_events": [], "lessons": [], "result": result}
    path = root / "factories" / "dev" / "runs" / "2026-12" / f"{rid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{records.dump_yaml(fields)}---\n")


def first(root, monkeypatch, text="# TODO: one"):
    fake = FakeSearch([line("a.py", 3, text)]).install(monkeypatch)
    [p] = run(root)["proposals"]
    return fake, p


def test_a_todo_that_moves_to_another_line_is_not_filed_again(quiet, monkeypatch):
    fake, _ = first(quiet, monkeypatch)
    fake.lines = [line("a.py", 40, "  # TODO: one  ")]  # lines added above it, and spaces around it
    assert run(quiet, now=LATER)["proposals"] == [] and len(filed(quiet)) == 1


def test_the_same_text_in_another_file_is_a_new_candidate(quiet, monkeypatch):
    fake, _ = first(quiet, monkeypatch)
    fake.lines = [line("b.py", 3, "# TODO: one")]
    assert [p["source"]["ref"] for p in run(quiet, now=LATER)["proposals"]] == ["app:b.py:3"]


def test_an_open_proposal_blocks_however_its_line_moves(quiet, monkeypatch):
    fake, _ = first(quiet, monkeypatch)
    for n, at in ((7, LATER), (2, "2026-12-30T10:00:00Z")):
        fake.lines = [line("a.py", n, "# TODO: one")]
        assert run(quiet, now=at)["proposals"] == []


def test_a_rejected_proposal_blocks_for_ever(quiet, monkeypatch):
    fake, p = first(quiet, monkeypatch)
    take(quiet, p["intake"], "rejected")
    run_record(quiet, p["intake"], result="done")  # a run, even a finished one, doesn't lift a rejection
    fake.lines = [line("a.py", 12, "# TODO: one")]
    assert run(quiet, now=LATER)["proposals"] == []


def test_a_taken_proposal_blocks_before_its_run_exists_and_while_it_is_open(quiet, monkeypatch):
    fake, p = first(quiet, monkeypatch)
    take(quiet, p["intake"], "taken")
    assert run(quiet, now=LATER)["proposals"] == []  # no run record yet
    run_record(quiet, p["intake"])  # the lead's run for it, still open
    fake.lines = [line("a.py", 5, "# TODO: one")]
    assert run(quiet, now="2026-12-30T10:00:00Z")["proposals"] == []


def test_once_the_run_has_a_result_the_same_key_may_be_filed_again(quiet, monkeypatch):
    fake, p = first(quiet, monkeypatch)
    take(quiet, p["intake"], "taken")
    run_record(quiet, p["intake"], result="done")  # done, but the TODO is still there
    fake.lines = [line("a.py", 9, "# TODO: one")]
    [again] = run(quiet, now=LATER)["proposals"]
    assert again["intake"] != p["intake"] and len(filed(quiet)) == 2


def test_a_second_open_run_for_the_item_still_blocks(quiet, monkeypatch):
    _, p = first(quiet, monkeypatch)
    take(quiet, p["intake"], "taken")
    run_record(quiet, p["intake"], result="failed")
    run_record(quiet, p["intake"], rid="dev-lead-20261230T083000Z-cd34")  # a retry, still open
    assert run(quiet, now=LATER)["proposals"] == []


def test_a_taken_check_proposal_blocks_until_its_run_has_a_result(quiet, monkeypatch):
    FakeSearch([]).install(monkeypatch)
    event(quiet, "failed", role="reviewer-1", fields={
        "effect_type": "merge_code_pr", "effect_key": "pr=7", "effect_id": "dev-lead-x", "checker": "reviewer-1",
        "evidence": {"note": "merged the wrong head"}})
    [p] = run(quiet)["proposals"]
    assert p["source"]["kind"] == "check"
    take(quiet, p["intake"], "taken")
    assert run(quiet, now=LATER)["proposals"] == []
    run_record(quiet, p["intake"], result="done")
    assert [q["source"]["ref"] for q in run(quiet, now="2026-12-30T10:00:00Z")["proposals"]] == [p["source"]["ref"]]


def test_a_run_record_whose_trigger_isnt_an_object_names_no_item(quiet, monkeypatch):
    _, p = first(quiet, monkeypatch)
    take(quiet, p["intake"], "taken")
    path = quiet / "factories" / "dev" / "runs" / "2026-12" / f"{RUN}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{records.dump_yaml({'id': RUN, 'trigger': 'message:example', 'result': 'done'})}---\n")
    assert run(quiet, now=LATER)["proposals"] == []  # still no run for the item, so it still blocks
