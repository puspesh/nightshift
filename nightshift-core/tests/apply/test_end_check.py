"""S3 T3: `factory end-check NAME` (acceptance check 5, the end-check part).

Met or not met, with evidence, for the date, goal and all-tasks-done forms of ends_when; read only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import ns
from nslib import records

CORE = Path(__file__).resolve().parents[2]


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "nightshift"
    (r / "factories/launch/type").mkdir(parents=True)
    (r / "nightshift.yaml").write_text("time_zone: Asia/Kolkata\nfactories: [launch]\n")
    (r / "factories/launch/type/type.yaml").write_text("type: devtype\nlifetime: always-on\n")
    return r


def factory(root, ends_when=None, lifetime="temporary", name="launch", targets=None):
    lines = [f"factory: {name}", f"lifetime: {lifetime}"]
    if ends_when is not None:
        lines.append(f"ends_when: {ends_when}")
    if targets:
        goals = [{"id": gid, "what": f"made-up goal {gid}", "measure": "a made-up dashboard", "target": t}
                 for gid, t in targets.items()]
        lines.append(f"goals: {json.dumps(goals)}")
    (root / f"factories/{name}/factory.yaml").write_text("\n".join(lines) + "\n")


def status(root, area=None, **fields):
    name = f"status-{area}.json" if area else "status.json"
    (root / "factories/launch" / name).write_text(json.dumps({"factory": "launch", **fields}))


def run(root, *args, now="2026-12-30T10:00:00Z", role="dev-lead", capsys=None):
    code = ns.main(["--root", str(root), "--now", now, "--role", role, "factory", "end-check", *args])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    return code, out


def condition_validator():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(p.read_text()) for p in (CORE / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    change = next(s for s in schemas if s["$id"].endswith("/change.json"))
    sub = {"$ref": change["$id"] + "#/$defs/end/properties/condition_met"}
    return jsonschema.Draft202012Validator(sub, registry=registry)


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


# --------------------------------------------------------------------------
# date


@pytest.mark.parametrize("now, met", [
    ("2026-12-31T18:29:59Z", False),  # 23:59:59 on 31 Dec in the project's zone (UTC+5:30)
    ("2026-12-31T18:30:00Z", True),  # 00:00 on 1 Jan there, still 31 Dec in UTC
    ("2027-01-05T10:00:00Z", True),
])
def test_date_is_met_on_or_after_it_in_the_project_time_zone(root, capsys, now, met):
    factory(root, "{date: 2027-01-01}")
    code, out = run(root, "launch", now=now, capsys=capsys)
    assert code == 0 and out["ok"]
    assert (out["temporary"], out["met"], out["ends_when"]) == (True, met, "date")
    assert "2027-01-01" in out["evidence"] and "today is" in out["evidence"]
    assert out["checked_at"] == now
    assert out["condition_met"] == {"met": met, "ends_when": "date", "evidence": out["evidence"],
                                    "checked_at": now}
    condition_validator().validate(out["condition_met"])


# --------------------------------------------------------------------------
# goal_met


def goal(value, target, at, gid="G1"):
    return {"goal": gid, "value": value, "target": target, "measured_at": at, "source": "made-up dashboard"}


def test_goal_is_met_when_its_latest_reading_reaches_the_target(root, capsys):
    factory(root, "{goal_met: G1}", targets={"G1": ">= 100 signups", "G2": ">= 1"})
    status(root, goals=[goal(120, 100, "2026-12-29T09:00:00Z"), goal(80, 100, "2026-12-30T09:00:00Z"),
                        goal(500, 100, "2026-12-30T09:30:00Z", gid="G2")])
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and out["met"] is False and out["ends_when"] == "goal_met"
    # the latest reading, not the best one
    assert out["evidence"] == "G1 reads 80 against its target >= 100 signups, measured 2026-12-30T09:00:00Z"
    status(root, area="web", goals=[goal(101, 100, "2026-12-30T09:45:00Z")])  # a later reading in another area
    code, out = run(root, "launch", capsys=capsys)
    assert out["met"] is True and "101 against its target >= 100 signups" in out["evidence"]
    condition_validator().validate(out["condition_met"])


@pytest.mark.parametrize("target, value, met", [
    (">= 99.9%", 99.9, True), (">= 99.9%", 99.8, False),
    ("> 10", 10, False), ("> 10", 11, True),
    ("< 1 day", 0.5, True), ("< 1 day", 1, False), ("< 1 day", 3, False),
    ("<= 2 hours", 2, True), ("<= 2 hours", 2.5, False),
    ("= 0 open incidents", 0, True), ("= 0 open incidents", 1, False),
    ("\u2265 1,000 readers", 1000, True), ("\u2264 5", 6, False),
])
def test_the_comparison_comes_from_the_goal_target(root, capsys, target, value, met):
    factory(root, "{goal_met: G1}", targets={"G1": target})
    # the reading's own numeric target never decides: a lower-is-better goal at its worst stays unmet
    status(root, goals=[goal(value, 0, "2026-12-30T09:00:00Z")])
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and out["met"] is met, out
    assert f"against its target {target}," in out["evidence"]


@pytest.mark.parametrize("target", ["99.9% uptime", "about 100", "fast", "more than 10", ">= ten", ">="])
def test_an_unreadable_target_is_not_met(root, capsys, target):
    factory(root, "{goal_met: G1}", targets={"G1": target})
    status(root, goals=[goal(10**6, 0, "2026-12-30T09:00:00Z")])
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and out["met"] is False
    assert out["evidence"].startswith(f"G1's target {target!r} can't be read as a comparison")
    condition_validator().validate(out["condition_met"])


def test_a_goal_the_factory_doesnt_define_is_not_met(root, capsys):
    factory(root, "{goal_met: G2}", targets={"G1": ">= 1"})
    status(root, goals=[goal(5, 1, "2026-12-30T09:00:00Z", gid="G2")])
    code, out = run(root, "launch", capsys=capsys)
    assert out["met"] is False and out["evidence"].startswith("G2 isn't one of the factory's goals")


def test_goal_without_a_reading_is_not_met(root, capsys):
    factory(root, "{goal_met: G3}", targets={"G3": ">= 1"})
    status(root, goals=[goal(5, 1, "2026-12-30T09:00:00Z")])
    code, out = run(root, "launch", capsys=capsys)
    assert out["met"] is False and out["evidence"] == "no reading of G3 in the lead's status"


# --------------------------------------------------------------------------
# tasks_done


def test_tasks_done_counts_open_tasks_in_every_area(root, capsys):
    factory(root, "{tasks_done: true}")
    status(root, tasks=[{"id": "a/v1/T1", "stage": "done", "stage_since": "2026-12-29T10:00:00Z"}])
    status(root, area="web", tasks=[{"id": "b/v1/T1", "stage": "review", "stage_since": "2026-12-30T09:00:00Z"},
                                    {"id": "b/v1/T2", "stage": "ready", "stage_since": "2026-12-30T09:00:00Z"}])
    code, out = run(root, "launch", capsys=capsys)
    assert out["met"] is False and out["ends_when"] == "tasks_done"
    assert out["evidence"] == "2 open task(s) of 3 in the lead's status"
    status(root, area="web", tasks=[{"id": "b/v1/T1", "stage": "done", "stage_since": "2026-12-30T09:30:00Z"}])
    code, out = run(root, "launch", capsys=capsys)
    assert out["met"] is True and out["evidence"] == "0 open task(s) of 2 in the lead's status"
    condition_validator().validate(out["condition_met"])


def test_tasks_done_with_no_task_rows_is_not_met(root, capsys):
    factory(root, "{tasks_done: true}")
    status(root, tasks=[])
    status(root, area="web", goals=[])
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and out["met"] is False
    assert out["evidence"] == "no task rows in the lead's status, so nothing shows the tasks are done"
    condition_validator().validate(out["condition_met"])


@pytest.mark.parametrize("form", ["{tasks_done: true}", "{goal_met: G1}"])
def test_no_status_file_means_not_met(root, capsys, form):
    factory(root, form)
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and out["met"] is False and "no status file" in out["evidence"]


# --------------------------------------------------------------------------
# Not temporary, unknown, read only


def test_a_factory_that_isnt_temporary(root, capsys):
    factory(root, lifetime="always-on")
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and (out["temporary"], out["met"], out["condition_met"]) == (False, False, None)
    condition_validator().validate(out["condition_met"])


def test_the_type_lifetime_counts_when_the_factory_sets_none(root, capsys):
    (root / "factories/launch/type/type.yaml").write_text("type: t\nlifetime: temporary\nends_when: {date: 2026-12-01}\n")
    (root / "factories/launch/factory.yaml").write_text("factory: launch\n")
    code, out = run(root, "launch", capsys=capsys)
    assert out["temporary"] is True and out["met"] is True


def test_temporary_without_ends_when_is_never_met(root, capsys):
    factory(root)
    code, out = run(root, "launch", capsys=capsys)
    assert code == 0 and out["temporary"] is True and out["met"] is False and out["ends_when"] is None
    assert out["condition_met"] is None


def test_unknown_factory_exits_4_and_bad_names_exit_2(root, capsys):
    factory(root, "{tasks_done: true}")
    code, out = run(root, "nosuch", capsys=capsys)
    assert code == 4 and not out["ok"]
    code, out = run(root, "../launch", capsys=capsys)
    assert code == 2
    code, _ = run(root, capsys=capsys)
    assert code == 2


@pytest.mark.parametrize("role", ["dev-lead", "steward", "orchestrator", "coder-1"])
def test_anyone_may_run_it_and_it_writes_nothing(root, capsys, role):
    factory(root, "{date: 2026-12-01}")
    status(root, tasks=[])
    before = files(root)
    code, out = run(root, "launch", role=role, capsys=capsys)
    assert code == 0 and out["met"] is True
    assert files(root) == before


def test_other_factory_subcommands_are_unknown(root, capsys):
    code = ns.main(["--root", str(root), "factory", "remove"])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 2 and not out["ok"]
