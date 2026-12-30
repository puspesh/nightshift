"""S2 T2: the flow generator (acceptance checks 1 to 4 of plan status-generators v1).

Every stage is counted from the record the plan's table names, with fixture records and a fixed clock.
"""
import json
from pathlib import Path

import pytest

from flow_helpers import NOW, Project, ago
from nslib import Refused, flow

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

CORE = Path(__file__).resolve().parents[2]
STAGES = ["in", "triage", "queue", "plan", "build", "review", "waiting_on_owner", "live"]


@pytest.fixture
def p(ns_root):
    return Project(ns_root)


def validator():
    schemas = [json.loads(x.read_text()) for x in (CORE / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = next(s for s in schemas if s["$id"].endswith("/flow.json"))
    return jsonschema.Draft202012Validator(s, registry=registry)


def stage(p, name, factory=None):
    data = flow.build(p.ctx())
    view = data if factory is None else data["factories"][factory]
    return view["stages"][name]


def task(tid, stage_name, since, blocked=False):
    row = {"id": tid, "stage": stage_name, "stage_since": since}
    if blocked:
        row["blocked"] = True
        row["waits_on"] = ["R-3"]
    return row


# --------------------------------------------------------------------------
# Check 1: the file


def test_writes_a_valid_file_with_eight_stages_for_all_and_each(p):
    p.intake(ago(10))
    p.status(tasks=[task("a/v1/T1", "build", ago(30))])
    out = flow.write(p.ctx())
    assert out["written"] == ["status/flow.json"]
    data = json.loads((p.root / "status/flow.json").read_text())
    validator().validate(data)
    assert list(data["stages"]) == STAGES and list(data["factories"]) == ["dev"]
    assert list(data["factories"]["dev"]["stages"]) == STAGES
    for s in data["stages"].values():
        assert set(s) == {"count", "oldest_wait", "blocked", "oldest_blocked_wait", "limit", "median",
                          "finished_24h", "state"}
    assert flow.write(p.ctx())["unchanged"] == ["status/flow.json"]  # same content: left alone


def test_only_the_orchestrator_writes_it(p):
    with pytest.raises(Refused):
        flow.write(p.ctx(role="dev-lead"))
    assert not (p.root / "status/flow.json").exists()


def test_an_empty_project_validates(p):
    data = flow.build(p.ctx())
    validator().validate({"skill": "0.1.0", "written_at": NOW, **data})
    assert all(s["count"] == 0 and s["state"] == "green" for s in data["stages"].values())
    assert data["bottleneck"] is None


# --------------------------------------------------------------------------
# Check 2: one test per stage, each from its record


def test_in_counts_intake_received_in_24_hours(p):
    p.intake(ago(10))
    p.intake(ago(23 * 60))
    p.intake(ago(25 * 60))
    s = stage(p, "in")
    assert s["count"] == 2 and s["finished_24h"] == 2 and s["oldest_wait"] is None  # a rate, not a queue


def test_triage_holds_untriaged_events_and_times_triaged_ones(p):
    p.intake(ago(8), kind="event")  # waiting for triage
    p.intake(ago(60), kind="event", triaged=ago(57))  # triaged in 3 minutes
    p.intake(ago(5))  # a request never goes through triage
    s = stage(p, "triage")
    assert s["count"] == 1 and s["oldest_wait"] == 8 * 60
    assert s["median"] == 3 * 60 and s["finished_24h"] == 1
    assert s["state"] == "red"  # 8 min over the 5 min default


def test_queue_holds_untaken_intake_and_ready_or_waiting_tasks(p):
    taken = p.intake(ago(90))
    rejected = p.intake(ago(80))
    p.intake(ago(40))  # not taken yet
    p.status(taken=[{"intake": taken, "decision": "taken", "at": ago(60)},
                    {"intake": rejected, "decision": "rejected", "at": ago(70)}],
             tasks=[task("a/v1/T1", "ready", ago(20)), task("a/v1/T2", "waiting", ago(50), blocked=True),
                    task("a/v1/T3", "build", ago(5))])
    s = stage(p, "queue")
    assert s["count"] == 3  # one intake item and two tasks
    assert s["oldest_wait"] == 50 * 60 and s["blocked"] == 1 and s["oldest_blocked_wait"] == 50 * 60
    assert s["finished_24h"] == 2 and s["median"] == 20 * 60  # taken after 30 and rejected after 10 minutes


def test_queue_reads_every_area_status(p):
    p.status(area="web", tasks=[task("a/v1/T1", "ready", ago(5))])
    p.status(area="api", tasks=[task("b/v1/T1", "waiting", ago(7))])
    assert stage(p, "queue")["count"] == 2


def test_plan_counts_plans_in_draft_or_waiting(p):
    p.run([], plan="pricing/v2", started=ago(120))
    p.status(plans=[{"slug": "pricing", "version": 2, "status": "waiting"},
                    {"slug": "faq", "version": 1, "status": "draft"},
                    {"slug": "old", "version": 1, "status": "done"}])
    s = stage(p, "plan")
    assert s["count"] == 2 and s["oldest_wait"] == 120 * 60  # from the plan's first run; faq has none


@pytest.mark.parametrize("name", ["build", "review"])
def test_build_and_review_count_status_tasks(p, name):
    p.status(tasks=[task("a/v1/T1", name, ago(20)), task("a/v1/T2", name, ago(45), blocked=True),
                    task("a/v1/T3", "done", ago(1))])
    s = stage(p, name)
    assert s["count"] == 2 and s["blocked"] == 1  # blocked counts in its stage, never as one
    assert s["oldest_wait"] == 45 * 60 and s["state"] == "red"


def test_waiting_on_owner_counts_waiting_json_items_without_doc_edits(p):
    p.waiting([{"number": "R-4", "request": "x", "kind": "approval", "factory": "dev", "short": "s",
                "since": ago(30), "unblocks": []},
               {"number": "R-5", "request": "y", "kind": "question", "factory": None, "short": "s",
                "since": ago(10), "unblocks": []},
               {"number": "L-2", "request": "z", "kind": "fyi", "factory": "dev", "short": "s",
                "since": ago(300), "unblocks": []}])
    rid = "dev-lead-20261230T000001Z-aaaa"
    p.event("asked", ago(100), number="R-1", request=rid)
    p.event("answer", ago(40), request=rid, answer="yes")
    s = stage(p, "waiting_on_owner")
    assert s["count"] == 2 and s["oldest_wait"] == 30 * 60
    assert s["finished_24h"] == 1 and s["median"] == 60 * 60
    assert stage(p, "waiting_on_owner", "dev")["count"] == 1  # the project-level one is only in the total


def test_live_counts_effects_waiting_for_a_check_and_verified_ones(p):
    fx = dict(effect_type="merge_code_pr", effect_key="k", evidence={"note": "n"})
    a = p.event("intent", ago(200), effect_id="e1", **{k: v for k, v in fx.items() if k != "evidence"})
    p.event("done", ago(90), effect_id=a, **fx)
    p.event("pending-check", ago(80), effect_id=a, checker="reviewer", next_check_at=ago(-10), **fx)
    b = p.event("intent", ago(200), effect_id="e2", **{k: v for k, v in fx.items() if k != "evidence"})
    p.event("done", ago(60), effect_id=b, **fx)
    p.event("verified", ago(20), effect_id=b, checker="reviewer", **fx)
    s = stage(p, "live")
    assert s["count"] == 1 and s["oldest_wait"] == 90 * 60
    assert s["finished_24h"] == 1 and s["median"] == 40 * 60
    assert s["limit"] is None and s["state"] == "green"
    c = p.event("intent", ago(200), effect_id="e3", **{k: v for k, v in fx.items() if k != "evidence"})
    p.event("done", ago(30), effect_id=c, **fx)
    p.event("failed", ago(10), effect_id=c, checker="reviewer", **fx)
    assert stage(p, "live")["state"] == "red"


def test_live_is_red_for_an_unverifiable_check(p):
    fx = dict(effect_type="merge_code_pr", effect_key="k")
    a = p.event("intent", ago(200), effect_id="e1", **fx)
    p.event("done", ago(60), effect_id=a, evidence={"note": "n"}, **fx)
    p.event("unverifiable", ago(10), effect_id=a, checker="reviewer", evidence={"note": "n"}, **fx)
    s = stage(p, "live")
    assert s["state"] == "red" and s["count"] == 0  # needs a look, though nothing waits on a check


# --------------------------------------------------------------------------
# Check 3: state, bottleneck and limits


def test_state_thresholds(p):
    p.status(tasks=[task("a/v1/T1", "review", ago(19))])  # dev's own review limit: 30m
    assert stage(p, "review", "dev")["state"] == "amber"  # 19 of 30 minutes is over 60%
    assert stage(p, "review")["state"] == "amber"  # the total judges each item by its own factory's limit
    p.status(tasks=[task("a/v1/T1", "review", ago(31))])
    assert stage(p, "review", "dev")["state"] == "red"


def test_limits_come_from_the_effective_rules(p):
    lim = {k: s["limit"] for k, s in flow.build(p.ctx())["factories"]["dev"]["stages"].items()}
    assert lim == {"in": 300, "triage": 300, "queue": 3600, "plan": 14400, "build": 3 * 3600,
                   "review": 30 * 60, "waiting_on_owner": 14400, "live": None}
    top = {k: s["limit"] for k, s in flow.build(p.ctx())["stages"].items()}
    assert set(top.values()) == {None}  # factories' limits can differ, so the total shows none
    assert flow.default_limits(p.root)["queue"] == 3600  # nightshift.yaml over the schema's default
    assert flow.default_limits(p.root)["review"] == 7200


def test_the_total_judges_each_item_by_its_own_factory(ns_root):
    p = Project(ns_root, factories=("dev", "web"))
    (p.root / "factories/web/factory.yaml").write_text("factory: web\n")  # web keeps the 2h review default
    p.status(factory="dev", tasks=[task("a/v1/T1", "review", ago(40))])  # 40 of dev's 30 min: red
    p.status(factory="web", tasks=[task("b/v1/T1", "review", ago(90))])  # 90 of 120 min: amber
    data = flow.build(p.ctx())
    assert data["factories"]["dev"]["stages"]["review"]["state"] == "red"
    assert data["factories"]["web"]["stages"]["review"]["state"] == "amber"
    assert data["stages"]["review"]["state"] == "red"  # the worst of the factories
    assert data["stages"]["review"]["oldest_wait"] == 90 * 60  # still the oldest item overall
    assert data["bottleneck"] == "review" and data["factories"]["web"]["bottleneck"] is None


def test_the_total_bottleneck_is_the_largest_ratio_over_its_own_limit(ns_root):
    p = Project(ns_root, factories=("dev", "web"))
    (p.root / "factories/web/factory.yaml").write_text("factory: web\n")
    p.status(factory="dev", tasks=[task("a/v1/T1", "review", ago(45))])  # 45 of 30 min: 1.5
    p.status(factory="web", tasks=[task("b/v1/T1", "build", ago(5 * 60))])  # 300 of 180 min: 1.67
    assert flow.build(p.ctx())["bottleneck"] == "build"
    p.status(factory="web", tasks=[task("b/v1/T1", "build", ago(4 * 60))])  # 240 of 180 min: 1.33
    assert flow.build(p.ctx())["bottleneck"] == "review"


def test_a_project_level_item_is_judged_by_the_defaults(p):
    p.waiting([{"number": "R-5", "request": "y", "kind": "question", "factory": None, "short": "s",
                "since": ago(3 * 60), "unblocks": []}])  # 3 of 4 hours: amber
    assert stage(p, "waiting_on_owner")["state"] == "amber"


def test_bottleneck_blocked_first_then_furthest_over(p):
    p.status(tasks=[task("a/v1/T1", "build", ago(5 * 60)), task("a/v1/T2", "review", ago(10), blocked=True)])
    assert flow.build(p.ctx())["factories"]["dev"]["bottleneck"] == "review"  # blocked beats over-limit
    p.status(tasks=[task("a/v1/T1", "build", ago(5 * 60)), task("a/v1/T2", "review", ago(40))])
    # build: 300 of 180 min = 1.67; review: 40 of 30 min = 1.33
    assert flow.build(p.ctx())["factories"]["dev"]["bottleneck"] == "build"


def test_waiting_on_owner_can_be_the_bottleneck(p):
    p.status(tasks=[task("a/v1/T1", "build", ago(4 * 60))])  # 240 of 180 min = 1.33
    p.waiting([{"number": "R-4", "request": "x", "kind": "approval", "factory": "dev", "short": "s",
                "since": ago(12 * 60), "unblocks": []}])  # 12h of 4h = 3
    assert flow.build(p.ctx())["factories"]["dev"]["bottleneck"] == "waiting_on_owner"


def test_no_bottleneck_when_nothing_is_over(p):
    p.status(tasks=[task("a/v1/T1", "build", ago(30))])
    assert flow.build(p.ctx())["bottleneck"] is None


def test_live_is_never_the_bottleneck(p):
    fx = dict(effect_type="merge_code_pr", effect_key="k")
    a = p.event("intent", ago(3000), effect_id="e1", **fx)
    p.event("done", ago(2000), effect_id=a, evidence={"note": "n"}, **fx)
    assert flow.build(p.ctx())["bottleneck"] is None


def test_factories_are_counted_apart(ns_root):
    p = Project(ns_root, factories=("dev", "web"))
    p.status(factory="dev", tasks=[task("a/v1/T1", "build", ago(10))])
    p.status(factory="web", tasks=[task("b/v1/T1", "build", ago(20)), task("b/v1/T2", "build", ago(5))])
    data = flow.build(p.ctx())
    assert data["stages"]["build"]["count"] == 3
    assert data["factories"]["dev"]["stages"]["build"]["count"] == 1
    assert data["factories"]["web"]["stages"]["build"]["oldest_wait"] == 20 * 60


# --------------------------------------------------------------------------
# Check 4: stage times from run record timelines, the same with any task store


def _timeline(p):
    p.run([{"at": ago(600), "stage": "ready", "task": "a/v1/T1", "note": "planned"},
           {"at": ago(560), "stage": "waiting", "task": "a/v1/T1", "note": "waits on T0"},
           {"at": ago(500), "stage": "build", "task": "a/v1/T1", "note": "started"},
           {"at": ago(380), "stage": "review", "task": "a/v1/T1", "note": "PR open"},
           {"at": ago(350), "stage": "done", "task": "a/v1/T1", "note": "merged"}])
    p.run([{"at": ago(300), "stage": "build", "task": "a/v1/T2", "note": "started"},
           {"at": ago(240), "stage": "review", "task": "a/v1/T2", "note": "PR open"},
           {"at": ago(230), "stage": "build", "task": "a/v1/T2", "note": "fixes"},
           {"at": ago(200), "stage": "review", "task": "a/v1/T2", "note": "again"}])
    p.run([{"at": ago(9 * 24 * 60), "stage": "build", "task": "old/v1/T1", "note": "long ago"},
           {"at": ago(9 * 24 * 60 - 30), "stage": "review", "task": "old/v1/T1", "note": "long ago"}])


def test_median_uses_run_record_timelines_over_7_days(p):
    _timeline(p)
    s = flow.build(p.ctx())["stages"]
    assert s["queue"]["median"] == 100 * 60  # ready then waiting is one queue spell: 100 min
    assert s["build"]["median"] == 60 * 60  # 120, 60 and 30 min; the 9-day-old spell is left out
    assert s["review"]["median"] == 20 * 60  # 30 and 10 min
    assert s["build"]["finished_24h"] == 3 and s["review"]["finished_24h"] == 2


@pytest.mark.parametrize("store", ["files", "example-store"])
def test_median_is_the_same_with_any_task_store(ns_root, store):
    p = Project(ns_root, task_store=store)
    _timeline(p)
    # a task store's own files saying something else are never read
    p.md("factories/dev/tasks/a__v1__T1.md", {"id": "a/v1/T1", "stage": "build", "stage_since": ago(1)})
    s = flow.build(p.ctx())["stages"]
    assert (s["queue"]["median"], s["build"]["median"], s["review"]["median"]) == (6000, 3600, 1200)
    assert s["build"]["count"] == 0  # task counts come from status.json, which has none here
