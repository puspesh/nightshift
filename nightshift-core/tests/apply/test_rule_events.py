"""change apply writes the rule's events (plan approval-rules v3, T3; acceptance check 3's ground).

An approved change that adds rules/AR-1.md writes one ``rule`` event, action ``added``, with ``change`` the
change's id, the hash of the rule file as written and the change's own ledger event as source; after it,
``rule check`` finds the rule in force. A later change that edits the rule writes ``changed``. A change
that touches no rule writes none, and applying a change again writes no second event. Every value is
made up.
"""

from __future__ import annotations

from apply_helpers import approve, block, drive, ok, run, validate, write
from nslib import hashing, ledger, records, rules
from test_change_path import files, init_project  # noqa: F401  (files is a fixture)

RULE = {"id": "AR-1", "short": "Small posts", "covers": "Small plans for one post", "factories": "all",
        "when": [{"kind": "max_size", "value": "S"}], "reviewer": "fresh_different_model", "sample": 5,
        "expires": "2027-03-31", "status": "active"}


def rule_text(**over) -> str:
    return records.join_front_matter({"skill": "0.1.0", "written_at": "2026-12-30T10:00:00Z",
                                      "role": "orchestrator", **RULE, **over})


def change_with(root, files, rel_texts: dict, tag: str) -> dict:
    body = "\n".join(block(rel, text) for rel, text in rel_texts.items())
    req = write(files.parent / f"{tag}.md", {"command": "/factory rules", "short": f"Rules {tag}"}, body)
    out = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    code, res = validate(root, out["id"])
    assert code == 0, res
    if out["class"] == "loosen":
        approve(root, out["id"], out["hash"])
    drive(root, out["id"])
    return out


def rule_events(root):
    return [e for e in ledger.events(root, kind="rule")]


def test_a_change_that_adds_a_rule_writes_added_and_puts_it_in_force(files):
    root = init_project(files)
    text = rule_text()
    out = change_with(root, files, {"rules/AR-1.md": text}, "add")
    assert out["class"] == "loosen"  # a rule is the owner's
    evs = rule_events(root)
    assert len(evs) == 1
    ev = evs[0]
    change_ev = next(e for e in ledger.events(root, kind="change") if e.get("change") == out["id"])
    assert (ev["rule"], ev["action"], ev["change"], ev["factory"]) == ("AR-1", "added", out["id"], None)
    assert ev["hash"] == hashing.digest((root / "rules" / "AR-1.md").read_text()) == hashing.digest(text)
    assert ev["source"] == {"kind": "ledger", "id": change_ev["id"]}
    assert ev["role"] == "orchestrator"
    # rule check finds it in force: it gets past the rule's standing to the request.
    assert rules.standing(root, "AR-1", text) == (ev, None)
    code, res = run(root, "orchestrator", "rule", "check", "--rule", "AR-1",
                    "--request", "orchestrator-20261230T090000Z-nnnn")
    assert code == 4 and "no request" in res["error"]["message"], res


def test_applying_again_writes_no_second_event(files):
    root = init_project(files)
    out = change_with(root, files, {"rules/AR-1.md": rule_text()}, "add")
    before = rule_events(root)
    again = ok(root, "orchestrator", "change", "apply", out["id"])
    assert again["applied"] is True
    assert rule_events(root) == before


def test_a_change_that_edits_the_rule_writes_changed(files):
    root = init_project(files)
    change_with(root, files, {"rules/AR-1.md": rule_text()}, "add")
    text = rule_text(sample=3)
    out = change_with(root, files, {"rules/AR-1.md": text}, "edit")
    evs = rule_events(root)
    assert [(e["action"], e["change"]) for e in evs][-1] == ("changed", out["id"])
    assert evs[-1]["hash"] == hashing.digest(text)
    assert rules.standing(root, "AR-1", text)[1] is None


def test_two_rules_in_one_change_get_one_event_each(files):
    root = init_project(files)
    out = change_with(root, files, {"rules/AR-1.md": rule_text(), "rules/AR-2.md": rule_text(id="AR-2")}, "two")
    assert sorted((e["rule"], e["action"], e["change"]) for e in rule_events(root)) == [
        ("AR-1", "added", out["id"]), ("AR-2", "added", out["id"])]


def test_a_change_that_touches_no_rule_writes_none(files):
    root = init_project(files)
    text = (root / "principles.md").read_text() + "\n| P99 | One more made-up rule. |\n"
    change_with(root, files, {"principles.md": text}, "principles")
    assert rule_events(root) == []
    assert [e for e in ledger.events(root, kind="change")], "the change itself was applied"
