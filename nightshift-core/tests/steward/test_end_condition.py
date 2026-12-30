"""S3 T4: the steward flags a temporary factory whose ends_when has been met for more than a day
with no end change proposed (acceptance check 5, the steward part).

The project is made up and minimal: one temporary factory, read through the real config code, so
``factory end-check`` answers as it would in a project.
"""
from __future__ import annotations

import json

import pytest

from nslib import records, steward

NOW = "2026-12-30T10:00:00Z"


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "nightshift"
    (r / "factories/launch/type").mkdir(parents=True)
    (r / "status").mkdir()
    (r / "nightshift.yaml").write_text("time_zone: Asia/Kolkata\nfactories: [launch]\n")
    (r / "factories/launch/type/type.yaml").write_text("type: devtype\nlifetime: always-on\n")
    agents = [{"role": "steward", "kind": "steward", "factory": None, "thread": "cmsg_01ExampleSteward",
               "model": "opus", "standing": True, "state": "running", "last_seen": NOW, "lead_number": 1}]
    (r / "status/agents.json").write_text(json.dumps({"agents": agents}))
    return r


def factory(root, ends_when, lifetime="temporary", goals=None):
    lines = ["factory: launch", f"lifetime: {lifetime}", f"ends_when: {ends_when}"]
    if goals:
        lines.append("goals: " + json.dumps([{"id": g, "what": "made-up goal", "measure": "made-up dashboard",
                                              "target": t} for g, t in goals.items()]))
    (root / "factories/launch/factory.yaml").write_text("\n".join(lines) + "\n")


def status(root, **fields):
    (root / "factories/launch/status.json").write_text(json.dumps({"factory": "launch", **fields}))


def ctx(root, now=NOW):
    return records.make_ctx(root, role="steward", now=records.parse_time(now), command="steward run")


def check(root, now=NOW):
    checks, flags, _ = steward.run_checks(ctx(root, now), ["end-condition"])
    assert [c["check"] for c in checks] == ["end-condition"]
    return checks[0], flags


def end_change(root, status_="proposed", remove=False):
    block = {"remove": {"ends": [{"factory": "launch"}]}} if remove else {"end": {"factory": "launch"}}
    (root / "changes").mkdir(exist_ok=True)
    (root / "changes/orchestrator-20261230T090000Z-endl.md").write_text(
        records.join_front_matter({"id": "orchestrator-20261230T090000Z-endl", "status": status_,
                                   "command": "/factory launch end", **block}, ""))


# --------------------------------------------------------------------------
# date: met since the start of the date, in the project's time zone (UTC+5:30 here)


@pytest.mark.parametrize("now, flagged", [
    ("2026-12-29T18:30:00Z", False),  # 00:00 on 30 Dec there: met, but only just
    ("2026-12-30T18:30:00Z", False),  # exactly a day: not more than a day
    ("2026-12-30T18:30:01Z", True),
])
def test_a_date_met_for_more_than_a_day_is_flagged(root, now, flagged):
    factory(root, "{date: 2026-12-30}")
    entry, flags = check(root, now)
    assert entry["met_since"] == {"launch": "2026-12-29T18:30:00Z"}
    assert bool(flags) is flagged and entry["result"] == ("flag" if flagged else "pass")
    if flagged:
        f = flags[0]
        assert f["factory"] == "launch" and f["check"] == "end-condition"
        assert "2026-12-30" in f["evidence"] and "met since 2026-12-29T18:30:00Z" in f["evidence"]


def test_not_met_or_not_temporary_is_never_flagged(root):
    factory(root, "{date: 2027-01-05}")
    entry, flags = check(root)
    assert flags == [] and entry["met_since"] == {} and "1 temporary" in entry["detail"]
    factory(root, "{date: 2026-12-01}", lifetime="always-on")
    entry, flags = check(root)
    assert flags == [] and "0 temporary" in entry["detail"]


# --------------------------------------------------------------------------
# a proposed end change silences it; a rejected one doesn't


def test_an_end_change_proposed_stops_the_flag(root):
    factory(root, "{date: 2026-12-01}")
    assert check(root)[1]
    end_change(root)
    assert check(root)[1] == []


def test_a_remove_covering_the_factory_stops_it_too(root):
    factory(root, "{date: 2026-12-01}")
    end_change(root, remove=True)
    assert check(root)[1] == []


@pytest.mark.parametrize("gone", ["rejected", "expired", "rolled-back"])
def test_a_rejected_end_change_doesnt(root, gone):
    factory(root, "{date: 2026-12-01}")
    end_change(root, status_=gone)
    assert len(check(root)[1]) == 1


# --------------------------------------------------------------------------
# tasks_done: met since the newest stage_since


def tasks(*since):
    return [{"id": f"launch-page/v1/T{i}", "stage": "done", "stage_since": s} for i, s in enumerate(since, 1)]


def test_tasks_done_is_dated_by_the_last_task_to_finish(root):
    factory(root, "{tasks_done: true}")
    status(root, tasks=tasks("2026-12-20T10:00:00Z", "2026-12-29T09:00:00Z"))
    entry, flags = check(root)
    assert entry["met_since"] == {"launch": "2026-12-29T09:00:00Z"} and len(flags) == 1
    status(root, tasks=tasks("2026-12-20T10:00:00Z", "2026-12-29T11:00:00Z"))
    assert check(root)[1] == []  # 23 hours ago


# --------------------------------------------------------------------------
# goal_met: the status keeps the latest reading only, so the steward carries when it first saw it met


def reading(value, at):
    return [{"goal": "G1", "value": value, "target": 500, "measured_at": at, "source": "made-up dashboard"}]


def test_a_met_goal_is_dated_from_the_first_run_that_saw_it(root):
    factory(root, "{goal_met: G1}", goals={"G1": ">= 500 signups"})
    status(root, goals=reading(520, "2026-12-29T08:00:00Z"))
    out = steward.run(ctx(root, "2026-12-29T09:00:00Z"))
    assert not [f for f in out["flags"] if f["check"] == "end-condition"]
    latest = records.read_json(root / "steward/latest.json")
    entry = next(c for c in latest["checks"] if c["check"] == "end-condition")
    assert entry["met_since"] == {"launch": "2026-12-29T08:00:00Z"}
    # The lead reports a newer reading each day; the first sighting still counts.
    status(root, goals=reading(540, "2026-12-30T08:00:00Z"))
    out = steward.run(ctx(root, "2026-12-30T09:00:00Z"))
    flagged = [f for f in out["flags"] if f["check"] == "end-condition"]
    assert len(flagged) == 1 and flagged[0]["request"]
    assert "met since 2026-12-29T08:00:00Z" in flagged[0]["evidence"]
    req, _ = records.read(root / "requests" / f"{flagged[0]['request']}.md")
    assert req["kind"] == "ask-orchestrator" and req["factory"] == "launch"
    # The same finding on the next run joins its open request.
    again = steward.run(ctx(root, "2026-12-31T09:00:00Z"))
    assert [f["request"] for f in again["flags"] if f["check"] == "end-condition"] == [flagged[0]["request"]]


def test_a_goal_that_stops_being_met_starts_over(root):
    factory(root, "{goal_met: G1}", goals={"G1": ">= 500 signups"})
    status(root, goals=reading(520, "2026-12-28T08:00:00Z"))
    steward.run(ctx(root, "2026-12-28T09:00:00Z"))
    status(root, goals=reading(480, "2026-12-29T08:00:00Z"))
    steward.run(ctx(root, "2026-12-29T09:00:00Z"))
    status(root, goals=reading(530, "2026-12-30T08:00:00Z"))
    entry, flags = check(root, "2026-12-30T09:00:00Z")
    assert entry["met_since"] == {"launch": "2026-12-30T08:00:00Z"} and flags == []


def test_the_steward_role_explains_the_check():
    from pathlib import Path
    text = (Path(steward.__file__).parents[2] / "roles" / "steward.md").read_text()
    assert "**`end-condition`**" in text and "more than a day" in text
