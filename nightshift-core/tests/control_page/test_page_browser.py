"""Acceptance check 4 in a headless browser (skipped where node or its browser library is missing;
the reviewer runs it with one): the page loads each of the spec's four sample days through a
stand-in for the files feature, under a fixed clock, and shows the status line, Needs you and
blocks the spec asks for; Escape and a tap outside close a panel, focus stays inside an open one,
the browser's Back steps back one level, copy says "Copied" only when it worked, tap targets
are at least 44 px, and no outside request is made.
"""
import functools
import json
import shutil
import subprocess

import pytest

from control_page_support import HERE, PAGE

NODE = shutil.which("node")


@functools.lru_cache(maxsize=None)
def visit(day):
    if not NODE:
        pytest.skip("no JavaScript runtime (node) installed")
    probe = subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True, text=True)
    if probe.returncode:
        pytest.skip("no headless browser library (playwright) for node")
    out = subprocess.run([NODE, str(HERE / "browser_check.cjs"), str(PAGE), day], capture_output=True, text=True, timeout=120)
    if out.returncode and "Executable doesn't exist" in out.stderr:
        pytest.skip("no browser installed for playwright")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize("day", ["normal", "bad", "first", "states"])
def test_every_day_loads_cleanly_and_reads_nothing_outside(day):
    r = visit(day)
    assert r["outside"] == [] and r["errors"] == []
    assert r["focusInside"] and r["escapeCloses"] and r["outsideCloses"]
    small = [t for t in r["targets"] if t["w"] < 44 or t["h"] < 44]
    assert small == [], small
    assert r["toast"].startswith("Couldn't copy. Copy it by hand: show ")  # the headless clipboard refuses
    if day != "first":
        assert r["backClosedPanel"] and r["backToProject"]


def test_normal_day():
    r = visit("normal")
    assert r["status"].startswith("Running normally") and "Paused until 14:00: merge_code_pr." in r["status"]
    assert r["needs"] == ["Approve env var for flags", "Which pricing tiers first?", "Merge pricing toggle UI \u00b7 after the freeze"]
    assert r["seeAll"] == ["See all 4"]  # the doc edits line is the fourth
    assert [(b["name"], b["state"]) for b in r["blocks"]] == [("development", "running"), ("content", "idle"), ("orchestrator", "running")]
    assert r["blocks"][0]["icons"] == ["incident", "release", "needs_you", "agents", "in_progress", "blocked"]
    assert r["blocks"][2]["icons"] == ["threads"]
    assert r["healthCount"] == "" and r["healthSentence"] == "No problems."


def test_bad_day():
    r = visit("bad")
    assert r["status"].startswith("development: incident \u00b7 site-down")  # the incident wins
    assert r["needs"][0] == "Roll back the last deploy"
    assert dict((b["name"], b["state"]) for b in r["blocks"]) == {"development": "incident", "content": "not_heard_from", "orchestrator": "running"}
    assert r["healthCount"] == "4"
    assert r["healthSentence"].startswith("4 problems: ") and r["healthSentence"].count("(") == r["healthSentence"].count(")")
    assert r["updated"] == "Updated 1 min ago"  # a lead wrote after the rebuild: page.json's own age shows


def test_first_day():
    r = visit("first")
    assert r["status"] == "Setup incomplete" and r["start"]
    assert r["needs"] == ["Approve project settings", "Allow the page to read files"]
    assert [b["name"] for b in r["blocks"]] == ["orchestrator"]


def test_edge_states_day():
    r = visit("states")
    assert dict((b["name"], b["state"]) for b in r["blocks"]) == {
        "content": "idle", "research": "unknown", "old-site": "ended", "marketing": "setup", "orchestrator": "running"}
    icons = dict((b["name"], b["icons"]) for b in r["blocks"])
    assert icons["research"] == [] and icons["marketing"] == ["needs_you"]  # unknown hides counts; setup shows needs you only
    assert r["status"] == "Setup incomplete"
    assert r["healthSentence"] == "1 problem: factories/research/status.json can't be read."
