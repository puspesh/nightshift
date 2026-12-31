"""Acceptance check 3: control-page/state.js decides the time-dependent states at view time.

Run under the system's JavaScript runtime with a fixed clock (skipped where none is installed):
the status line follows the spec's order, each block state follows its rule, the health list
holds exactly the five kinds, a lead silent since the last rebuild shows as a problem, and
page.json's own age shows when a source file is newer than the copy it was built from.
"""
import copy

from control_page_support import NOW, agent, at, block, one, page, run


def line(p, live=None):
    return one("statusLine", p, NOW, live or {})


def state(b, p=None, live=None):
    return one("blockState", b, p or page([b]), NOW, live or {})["key"]


# --- the status line, one test per case, in the spec's order -----------------------------------

def test_status_line_incident_wins_over_everything():
    inc = block(icons=dict(block()["icons"], incident={"key": "site-down", "source": "x"}))
    p = page([inc, block("content", "setup", setup_todos_open=1)],
             tools_failing=[{"name": "code_host", "last_error_at": at(5), "last_error": "e", "last_success_at": None, "source": "s"}])
    st = line(p)
    assert st["kind"] == "incident" and st["tone"] == "bad" and "site-down" in st["headline"]


def test_status_line_setup_comes_next():
    p = page([block(), block("content", "setup", setup_todos_open=2)],
             threads={"in_use": 6, "max": 6, "source": "s"})
    assert line(p)["kind"] == "setup" and line(p)["headline"] == "Setup incomplete"
    assert line(page([]))["kind"] == "setup"  # the first day: no factories yet


def test_status_line_health_problems_then():
    p = page(threads={"in_use": 6, "max": 6, "source": "s"})
    st = line(p)
    assert st["kind"] == "health" and st["headline"] == "Running \u00b7 1 problem" and st["problems"] == 1


def test_status_line_running_normally():
    st = line(page())
    assert st["kind"] == "normal" and st["headline"] == "Running normally" and st["problems"] == 0


def test_freeze_in_force_adds_a_line_until_it_ends():
    p = page()
    p["freeze"] = [{"announcement": "orchestrator-20261230T000000Z-f9z0", "audience": "all", "holds": ["merge_code_pr"], "ends_at": at(-60), "source": "a"},
                   {"announcement": "orchestrator-20261229T000000Z-f9z1", "audience": "all", "holds": ["deploy"], "ends_at": at(5), "source": "a"}]
    st = line(p)
    assert [f["holds"] for f in st["freezes"]] == [["merge_code_pr"]] and st["kind"] == "normal"


# --- block states, one test per state -----------------------------------------------------------

def test_running():
    assert state(block()) == "running"


def test_paused():
    assert state(block(state="paused")) == "paused"


def test_incident():
    assert state(block(state="incident")) == "incident"


def test_setup_incomplete():
    assert state(block(setup_todos_open=1)) == "setup"
    assert one("iconsShown", "setup") == ["needs_you"]


def test_idle_shows_idle_with_its_age():
    b = block(state="idle", written=180)
    r = one("blockState", b, page([b]), NOW, {})
    assert r["key"] == "idle" and r["note"] == "3 h"


def test_idle_turns_red_only_past_26_hours():
    assert state(block(state="idle", written=26 * 60 - 1)) == "idle"
    assert state(block(state="idle", written=26 * 60 + 1)) == "not_heard_from"


def test_idle_with_open_work_past_the_run_deadline():
    b = block(state="idle", written=120, open_work=2, run_deadline=at(30))
    assert state(b) == "not_heard_from"
    assert state(dict(b, open_work=0)) == "idle"
    assert state(dict(b, run_deadline=at(-30))) == "idle"  # the deadline hasn't passed


def test_not_heard_from_when_the_lead_is_silent_past_its_limit():
    b = block(written=5)
    silent = page([b], agents=[agent("development-lead", seen=27 * 60)])
    assert state(b, silent) == "not_heard_from"


def test_unknown_for_an_unreadable_file():
    b = block(readable=False, written_at=None, state=None)
    assert state(b) == "unknown" and one("iconsShown", "unknown") == []
    # a file page.json read fine but the page can't read now is unknown too, never ok
    assert state(block(), live={"factories/development/status.json": {"readable": False, "written_at": None}}) == "unknown"


def test_ended_shows_for_seven_days_then_hides():
    shown = one("blockState", block(state="ended", ended_at=at(6 * 24 * 60)), page(), NOW, {})
    gone = one("blockState", block(state="ended", ended_at=at(7 * 24 * 60 + 1)), page(), NOW, {})
    assert shown["key"] == "ended" and not shown["hidden"]
    assert gone["key"] == "ended" and gone["hidden"]


# --- health problems: exactly the five kinds ----------------------------------------------------

def test_health_list_holds_exactly_the_five_kinds():
    p = page(agents=[agent("development-lead", seen=27 * 60), agent("coder-1", "worker", seen=5, limit=14400)],
             tools_failing=[{"name": "code_host", "last_error_at": at(5), "last_error": "rate", "last_success_at": at(40), "source": "status/tools.json"}],
             threads={"in_use": 6, "max": 6, "source": "status/agents.json"},
             readings=[{"factory": "development", "role": "development-lead", "at": at(5), "memory": 60, "cpu": 20, "disk": 91, "line": 85, "over": ["disk"], "source": "x"}],
             status_files=[{"path": "factories/content/status.json", "readable": False, "written_at": None}])
    inc = copy.deepcopy(p)
    inc["blocks"][0]["state"] = "incident"
    inc["latest"] = [{"type": "release", "check": "failed"}]
    kinds = [x["kind"] for x in one("healthProblems", inc, NOW, {})]
    assert sorted(kinds) == sorted(["tool", "silent", "unreadable", "threads", "reading"])  # incidents and failed releases aren't


def test_a_lead_silent_since_the_last_rebuild_is_a_problem():
    # page.json was built when the lead had just checked in; the clock moved on past its limit.
    p = page(agents=[agent("development-lead", seen=0, limit=3600)])
    p["health_inputs"]["agents"][0]["last_seen"] = at(61)
    probs = one("healthProblems", p, NOW, {})
    assert [x["kind"] for x in probs] == ["silent"]
    assert one("healthProblems", page(agents=[agent("development-lead", seen=59, limit=3600)]), NOW, {}) == []


def test_a_null_limit_is_never_a_problem_by_itself():
    assert one("healthProblems", page(agents=[agent("coder-9", "worker", seen=5000, limit=None)]), NOW, {}) == []


def test_unreadable_now_counts_and_readable_again_clears():
    p = page(status_files=[{"path": "factories/content/status.json", "readable": False, "written_at": None}])
    assert [x["kind"] for x in one("healthProblems", p, NOW, {})] == ["unreadable"]
    assert one("healthProblems", p, NOW, {"factories/content/status.json": {"readable": True, "written_at": at(1)}}) == []
    q = page()
    assert [x["kind"] for x in one("healthProblems", q, NOW, {"status/tools.json": {"readable": False}})] == ["unreadable"]


def test_health_sentence_has_balanced_brackets():
    ours = one("healthSentence", one("healthProblems", page(threads={"in_use": 6, "max": 6, "source": "s"}), NOW, {}))
    assert ours == "1 problem: all 6 threads in use." and "(" not in ours and ")" not in ours
    assert one("healthSentence", []) == "No problems."


# --- page age, ring, stages ----------------------------------------------------------------------

def test_page_age_shows_when_a_source_is_newer():
    p = page()
    same = one("pageAge", p, NOW, {"factories/development/status.json": {"readable": True, "written_at": at(5)}})
    newer = one("pageAge", p, NOW, {"factories/development/status.json": {"readable": True, "written_at": at(1)}})
    assert not same["stale"]
    assert newer["stale"] and newer["text"] == "Updated 2 min ago" and newer["newer"] == ["factories/development/status.json"]


def test_updated_is_the_oldest_running_factory_file():
    p = page([block(written=5), block("content", written=40), block("old", state="paused", written=900)])
    assert one("updated", p, NOW, {}) == {"age": 2400, "name": "content"}


def test_ring_follows_the_goals_direction():
    higher, lower, unknown = run(("ring", [{"value": 3, "target": 4, "pace_needed": None, "better": "higher"}]),
                                 ("ring", [{"value": 2, "target": 1, "pace_needed": None, "better": "lower"}]),
                                 ("ring", [{"value": 2, "target": 1, "pace_needed": None, "better": None}]))
    assert higher == {"claim": True, "onTrack": False, "pct": 75}
    assert lower == {"claim": True, "onTrack": False, "pct": 50}  # target over value when lower is better
    assert unknown["claim"] is False
    assert one("ring", {"value": 0.5, "target": 1, "pace_needed": None, "better": "lower"})["onTrack"] is True


def test_stage_colours_and_stuck_line():
    st = {"count": 1, "oldest_wait": 3000, "limit": 7200, "blocked": 0}
    assert run(("stageLevel", [st, 0]), ("stageLevel", [st, 1500]), ("stageLevel", [st, 4300]),
               ("stageLevel", [dict(st, blocked=1), 0]), ("stageLevel", [dict(st, count=0), 0]),
               ("stageLevel", [dict(st, limit=None), 0])) == ["good", "warn", "bad", "bad", "empty", "live"]
    b = block(stuck={"stage": "build", "oldest_wait": 9000, "limit": 14400, "blocked": 1, "oldest_blocked_wait": 1200, "source": "f"})
    assert one("stuckLine", b, "running", 0) == "! Build blocked, 20 min"  # a blocked stage beats a slow one
    assert one("stuckLine", b, "incident", 0) is None  # none during an incident
    slow = block(stuck={"stage": "review", "oldest_wait": 6000, "limit": 7200, "blocked": 0, "oldest_blocked_wait": None, "source": "f"})
    assert one("stuckLine", slow, "running", 0) == "\u23f3 Review slow, 1.7 h"
    assert one("stuckLine", dict(slow, stuck=dict(slow["stuck"], oldest_wait=1000)), "running", 0) is None


def test_needs_top_three_and_see_all():
    items = [{"group": "doable", "number": f"R-{i}", "icon": "approve", "short": f"item {i}", "since": at(i), "factory": "development",
              "command": f"show R-{i}"} for i in range(1, 5)]
    four = one("needs", page(needs=items), NOW)
    assert len(four["top"]) == 3 and four["more"] and four["count"] == 4
    three = one("needs", page(needs=items[:3]), NOW)
    assert not three["more"]
    held = dict(items[0], group="held")
    assert one("needs", page(needs=[held]), NOW)["top"][0]["text"].endswith("after the freeze")


# --- a file that can't be read is unknown, never empty or ok ------------------------------------

def test_readable_follows_status_files_and_the_pages_own_read():
    p = page(status_files=[{"path": "status/waiting.json", "readable": False, "written_at": None}])
    assert run(("readable", [p, {}, "status/waiting.json"]),
               ("readable", [p, {"status/waiting.json": {"readable": True, "written_at": at(1)}}, "status/waiting.json"]),
               ("readable", [page(), {"status/agents.json": {"readable": False}}, "status/agents.json"]),
               ("readable", [page(), {}, "status/agents.json"]),
               ("readable", [page(), {}, None])) == [False, True, False, True, True]


def test_needs_you_is_unknown_when_waiting_json_cant_be_read():
    items = [{"group": "doable", "number": "R-1", "icon": "approve", "short": "x", "since": at(1), "factory": "development", "command": "show R-1"}]
    p = page(needs=items, status_files=[{"path": "status/waiting.json", "readable": False, "written_at": None}])
    n = one("needs", p, NOW, None, {})
    assert n["unknown"] is True and n["count"] is None and n["all"] == []  # never "Nothing needs you"
    assert one("needs", page(needs=items), NOW, None, {})["unknown"] is False
    assert one("needs", page(needs=items), NOW, None, {"status/waiting.json": {"readable": False}})["unknown"] is True


def test_latest_says_releases_are_unknown_when_releases_json_cant_be_read():
    p = page(status_files=[{"path": "status/releases.json", "readable": False, "written_at": None}])
    assert one("latest", p, NOW, None, {})["unknown"] is True
    assert one("latest", page(), NOW, None, {})["unknown"] is False


def test_orchestrator_block_follows_its_silence():
    p = page(agents=[agent("orchestrator", "orchestrator", None, seen=27 * 60)])
    orch = p["blocks"][-1]
    assert one("blockState", orch, p, NOW, {})["key"] == "not_heard_from"
    assert one("blockState", orch, page(agents=[agent("orchestrator", "orchestrator", None, seen=5)]), NOW, {})["key"] == "running"
