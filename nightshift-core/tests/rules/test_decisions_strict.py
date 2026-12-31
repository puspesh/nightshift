"""core-follow-ups-4 T5 (acceptance check 5, D4): rules._decision_blocks reads decisions.md strictly.

Outside a decision block only one top-level # title before the first decision and an exact "None"
line (None, None open or None yet, with or without a full stop) may stand. A second # heading, or a
line that starts with "None" and goes on, makes the file unreadable, so no_product_decision fails
closed and the plan goes to the owner. All values are made up.
"""
from pathlib import Path

import pytest

from nslib import rules

CORE = Path(__file__).resolve().parents[2]
D1 = "## D1: post length\n\n- size: minor\n- status: settled\n- decided_by: acme-lead\n"


def problems(text):
    return rules._decision_blocks(text)[1]


@pytest.mark.parametrize("line", ["None", "None.", "None open", "None open.", "None yet", "None yet."])
def test_each_accepted_none_line_passes(line):
    assert problems(f"# Decisions\n\n{line}\n") == []
    assert problems(f"# Decisions\n\n{line}\n\n{D1}") == []


@pytest.mark.parametrize("line", [
    "None, except the price goes up 20%",
    "None open, but the price goes up",
    "None yet: price goes up",
    "None. The price goes up",
    "Nonesuch",
    "none",
])
def test_a_none_line_that_goes_on_is_unreadable(line):
    found = problems(f"# Decisions\n\n{line}\n")
    assert len(found) == 1 and "outside a decision" in found[0]


def test_a_decision_title_then_a_second_heading_is_unreadable():
    found = problems("# D1: price goes up\n\n# Decisions\n\nNone.\n")
    assert any("second # heading" in f for f in found)


def test_two_headings_before_the_first_decision_are_unreadable():
    found = problems("# Decisions\n\n# Price goes up 20%\n\n" + D1)
    assert len(found) == 1 and "second # heading" in found[0]


def test_a_second_heading_after_the_decisions_is_unreadable():
    found = problems("# Decisions\n\n" + D1 + "\n# Also: the price goes up\n")
    assert len(found) == 1 and "second # heading" in found[0]
    found = problems("# Decisions\n\n" + D1 + "\n# D2: price\n\n- size: minor\n- status: settled\n- decided_by: acme-lead\n")
    assert any("second # heading" in f for f in found)


@pytest.mark.parametrize("title", ["D1: price goes up 20%", "Price goes up 20%", "Decisions: price goes up 20%",
                                   "Decisions and the price", "decisions"])
def test_a_title_that_isnt_decisions_is_unreadable(title):
    """The design's own example: a "# D1: ..." title above "None." hid a decision as 0 decisions."""
    found = problems(f"# {title}\n\nNone.\n")
    assert len(found) == 1 and "isn't 'Decisions'" in found[0]


@pytest.mark.parametrize("title", ["Decisions", "Decisions: core-follow-ups-4", "Decisions: launch-week"])
def test_the_decisions_title_passes(title):
    assert problems(f"# {title}\n\nNone.\n") == []


def test_one_title_and_decisions_still_pass():
    blocks, found = rules._decision_blocks("# Decisions\n\n" + D1)
    assert found == [] and [h for h, _ in blocks] == ["D1: post length"]
    assert rules._decision_blocks(D1)[1] == [], "the title stays optional"


def plan(tmp_path, decisions):
    return {"decisions": decisions, "design": "# Plan\n\n## Open decisions\n\nNone.\n",
            "root": tmp_path, "factory": "acme"}


@pytest.mark.parametrize("text", [
    "# Decisions\n\nNone, except the price goes up 20%\n",
    "# Decisions\n\nNone open, but the price goes up\n",
    "# D1: price goes up\n\n# Decisions\n\nNone.\n",
    "# D1: price goes up 20%\n\nNone.\n",
    "# Decisions\n\n# Price goes up 20%\n\nNone.\n",
])
def test_no_product_decision_fails_closed(tmp_path, monkeypatch, text):
    monkeypatch.setattr(rules.records, "load_agents", lambda root, include_ended=False: [])
    ok, why = rules._no_product_decision(True, plan(tmp_path, text))
    assert ok is False and why


@pytest.mark.parametrize("line", ["None", "None.", "None open", "None open.", "None yet", "None yet."])
def test_no_product_decision_passes_on_an_exact_none(tmp_path, monkeypatch, line):
    monkeypatch.setattr(rules.records, "load_agents", lambda root, include_ended=False: [])
    ok, why = rules._no_product_decision(True, plan(tmp_path, f"# Decisions\n\n{line}\n"))
    assert ok is True, why


def test_formats_states_the_two_limits_once():
    text = (CORE / "docs" / "formats.md").read_text(encoding="utf-8")
    assert text.count("A second `#` heading anywhere fails") == 1
    assert text.count("`# Decisions` or `# Decisions: <plan slug>`") == 1
    assert text.count("a line that starts with \"None\" and goes on") == 1
