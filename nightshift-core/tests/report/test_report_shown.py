"""core-follow-ups-2 T2 (acceptance check 2): `report shown NUMBER [--day D]`, the deadline check as a command.

A number in the day's first report, in a -2 file or in the week's review gives true and the files; any other
number, day or week gives false; any role may run it and it writes nothing. Every value is made up.
"""
import json

import pytest

import ns
from nslib import records

NOW = "2026-12-30T21:00:00Z"  # 31 December in the project's time zone


@pytest.fixture
def root(ns_root):
    (ns_root / "nightshift.yaml").write_text("time_zone: Asia/Singapore\nfactories: [website]\n")
    put(ns_root, "reports/2026-12-31.md", ["R-1", "L-2"])
    put(ns_root, "reports/2026-12-31-2.md", ["R-1", "R-3"])
    put(ns_root, "reports/2026-12-30.md", ["R-4"])
    put(ns_root, "reviews/2026-W53.md", ["R-5", "R-1"])
    put(ns_root, "reviews/2026-W52.md", ["R-6"])
    return ns_root


def put(root, rel, shown):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{records.dump_yaml({'id': 'steward-20261231T070000Z-ab12', 'shown': shown})}---\n\nBody.\n")


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def shown(root, capsys, *args, role="web-lead"):
    code = ns.main(["--root", str(root), "--role", role, "--now", NOW, "report", "shown", *args])
    return code, json.loads(capsys.readouterr().out.strip())


def test_a_number_in_the_first_report_a_later_one_and_the_review(root, capsys):
    before = snapshot(root)
    code, out = shown(root, capsys, "R-1")
    assert code == 0, out
    assert out["day"] == "2026-12-31"  # today in the project's time zone, not in UTC
    assert out["files"] == ["reports/2026-12-31.md", "reports/2026-12-31-2.md", "reviews/2026-W53.md"]
    assert out["shown"] is True
    assert shown(root, capsys, "R-3")[1]["files"] == ["reports/2026-12-31-2.md"]  # only in the -2 file
    assert shown(root, capsys, "R-5")[1]["files"] == ["reviews/2026-W53.md"]  # only in the week's review
    assert snapshot(root) == before  # nothing written


@pytest.mark.parametrize("args", [("R-7",), ("R-4",), ("R-6",), ("R-1", "--day", "2026-12-21")])
def test_anything_else_is_false(root, capsys, args):
    code, out = shown(root, capsys, *args)
    assert code == 0 and out["shown"] is False and out["files"] == [], out


def test_day_picks_the_day_and_its_week(root, capsys):
    out = shown(root, capsys, "R-4", "--day", "2026-12-30")[1]
    assert out["files"] == ["reports/2026-12-30.md"] and out["shown"] is True
    assert shown(root, capsys, "R-5", "--day", "2026-12-28")[1]["files"] == ["reviews/2026-W53.md"]


@pytest.mark.parametrize("role", ["orchestrator", "steward", "coder-1"])
def test_any_role_may_ask(root, capsys, role):
    assert shown(root, capsys, "L-2", role=role)[1]["shown"] is True


def test_with_no_reports_yet_it_is_false(ns_root, capsys):
    code, out = shown(ns_root, capsys, "R-1")
    assert code == 0 and out["files"] == [] and out["shown"] is False


@pytest.mark.parametrize("args", [(), ("R1",), ("X-2",), ("R-0",), ("R-1", "--day", "31-12-2026"),
                                  ("R-1", "--day", "2026-02-30"), ("R-1", "R-2"), ("R-1", "--week", "2026-W53")])
def test_bad_arguments_exit_2(root, capsys, args):
    code, out = shown(root, capsys, *args)
    assert code == 2 and out["error"]["code"] == "usage", out
