"""core-follow-ups-3 T1: ``status publish`` records the page's artifact id (acceptance check 1).

It publishes nothing: it only writes ``published`` in status/page.json, and ``status rebuild`` keeps it.
"""
import json
from datetime import timedelta

import pytest

import ns
from test_page import NOW, Project, iso, rebuild, validate  # the same made-up project

ID_A, ID_B = "example-page-1", "example-page-2"


@pytest.fixture
def p(ns_root):
    project = Project(ns_root)
    rebuild(ns_root)
    return project


def run(p, capsys, *args, role="orchestrator", now=NOW):
    capsys.readouterr()
    code = ns.main(["--root", str(p.root), "--role", role, "--now", iso(now), "status", "publish", *args])
    return code, json.loads(capsys.readouterr().out)


def page(p):
    return json.loads((p.root / "status/page.json").read_text())


def test_sets_the_id_and_keeps_every_other_field(p, capsys):
    before = page(p)
    code, out = run(p, capsys, "--artifact", ID_A)
    assert code == 0, out
    assert out["artifact"] == ID_A and out["replaced"] is None and out["path"] == "status/page.json"
    after = page(p)
    assert after["published"] == {"artifact": ID_A, "recorded_at": iso(NOW), "replaced": None}
    assert {k: v for k, v in after.items() if k != "published"} == {k: v for k, v in before.items()
                                                                     if k != "published"}
    validate(after)


@pytest.mark.parametrize("role", ["web-lead", "steward", "coder-1", "someone-else"])
def test_only_the_orchestrator(p, capsys, role):
    before = (p.root / "status/page.json").read_text()
    code, out = run(p, capsys, "--artifact", ID_A, role=role)
    assert code == 3 and "orchestrator" in out["error"]["message"], out
    assert (p.root / "status/page.json").read_text() == before


def test_the_same_id_again_changes_nothing(p, capsys):
    run(p, capsys, "--artifact", ID_A)
    text = (p.root / "status/page.json").read_text()
    code, out = run(p, capsys, "--artifact", ID_A, now=NOW + timedelta(hours=1))
    assert code == 0 and out["artifact"] == ID_A and out["replaced"] is None, out
    assert (p.root / "status/page.json").read_text() == text


def test_a_different_id_needs_replace_and_records_the_old_one(p, capsys):
    run(p, capsys, "--artifact", ID_A)
    text = (p.root / "status/page.json").read_text()
    code, out = run(p, capsys, "--artifact", ID_B)
    assert code == 3 and ID_A in out["error"]["message"] and "--replace" in out["error"]["message"], out
    assert (p.root / "status/page.json").read_text() == text
    later = NOW + timedelta(hours=2)
    code, out = run(p, capsys, "--artifact", ID_B, "--replace", now=later)
    assert code == 0 and out["artifact"] == ID_B and out["replaced"] == ID_A, out
    assert page(p)["published"] == {"artifact": ID_B, "recorded_at": iso(later), "replaced": ID_A}
    validate(page(p))


def test_replace_on_a_first_publish_replaces_nothing(p, capsys):
    code, out = run(p, capsys, "--artifact", ID_A, "--replace")
    assert code == 0 and out["replaced"] is None, out


def test_status_rebuild_keeps_all_three(p, capsys):
    run(p, capsys, "--artifact", ID_A)
    run(p, capsys, "--artifact", ID_B, "--replace", now=NOW + timedelta(hours=1))
    want = page(p)["published"]
    p.agents([{"role": "orchestrator", "kind": "orchestrator", "factory": None, "standing": True,
               "state": "running", "last_seen": iso(NOW)}])  # the page's data changes
    _, again = rebuild(p.root, now=NOW + timedelta(hours=3))
    assert again["published"] == want
    validate(again)


@pytest.mark.parametrize("bad", ["", " ", "has space", "a/b", "-leading", "x" * 201, "two\nlines", "ok\n"])
def test_an_id_the_schema_refuses_exits_2(p, capsys, bad):
    before = (p.root / "status/page.json").read_text()
    code, out = run(p, capsys, "--artifact", bad)
    assert code == 2, out
    assert (p.root / "status/page.json").read_text() == before


def test_the_schema_and_the_command_agree_on_ids(p, capsys):
    jsonschema = pytest.importorskip("jsonschema")
    good = page(p)
    for value, ok in [("a1", True), ("x.y_z:1-2", True), ("a/b", False), ("", False)]:
        good["published"] = {"artifact": value}
        try:
            validate(good)
            valid = True
        except jsonschema.ValidationError:
            valid = False
        assert valid == ok, value


def test_no_page_yet_exits_4(ns_root, capsys):
    Project(ns_root)
    code = ns.main(["--root", str(ns_root), "--role", "orchestrator", "--now", iso(NOW),
                    "status", "publish", "--artifact", ID_A])
    out = json.loads(capsys.readouterr().out)
    assert code == 4 and "status rebuild" in out["error"]["message"], out
    assert not (ns_root / "status/page.json").exists()


def test_an_unreadable_page_exits_1_and_is_left_alone(p, capsys):
    (p.root / "status/page.json").write_text("{not json")
    code, out = run(p, capsys, "--artifact", ID_A)
    assert code == 1 and "status rebuild" in out["error"]["message"], out
    assert (p.root / "status/page.json").read_text() == "{not json"


def test_a_hand_edited_page_without_the_new_fields_still_works(p, capsys):
    data = page(p)
    data["published"] = {"artifact": None}
    (p.root / "status/page.json").write_text(json.dumps(data))
    code, out = run(p, capsys, "--artifact", ID_A)
    assert code == 0 and page(p)["published"]["recorded_at"] == iso(NOW), out


def test_it_publishes_nothing(p, capsys):
    """Only status/page.json changes: no ledger event, no other file."""
    files = {f.relative_to(p.root) for f in p.root.rglob("*") if f.is_file()}
    run(p, capsys, "--artifact", ID_A)
    assert {f.relative_to(p.root) for f in p.root.rglob("*") if f.is_file()} == files
    assert not (p.root / "ledger").exists() or not any((p.root / "ledger").rglob("*.md"))
