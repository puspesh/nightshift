"""core-follow-ups-2 T3: a plan row's `since` starts the Plan stage's wait (acceptance check 3)."""
import json
from pathlib import Path

import pytest

from flow_helpers import Project, ago
from nslib import flow

CORE = Path(__file__).resolve().parents[2]


@pytest.fixture
def p(ns_root):
    return Project(ns_root)


def plan_stage(p):
    return flow.build(p.ctx())["stages"]["plan"]


def test_the_wait_is_measured_from_since(p):
    p.run([], plan="pricing/v2", started=ago(120))
    p.status(plans=[{"slug": "pricing", "version": 2, "status": "waiting", "since": ago(300)}])
    s = plan_stage(p)
    assert s["count"] == 1 and s["oldest_wait"] == 300 * 60  # since wins over the first run


def test_since_counts_a_plan_with_no_run_record(p):
    p.status(plans=[{"slug": "faq", "version": 1, "status": "draft", "since": ago(45)}])
    assert plan_stage(p)["oldest_wait"] == 45 * 60


def test_without_since_the_earliest_run_is_used_as_before(p):
    p.run([], plan="pricing/v2", started=ago(120))
    p.status(plans=[{"slug": "pricing", "version": 2, "status": "waiting"}])
    assert plan_stage(p)["oldest_wait"] == 120 * 60


def test_a_since_that_isnt_a_time_falls_back_to_the_run(p):
    p.run([], plan="pricing/v2", started=ago(120))
    p.status(plans=[{"slug": "pricing", "version": 2, "status": "waiting", "since": "last week"}])
    assert plan_stage(p)["oldest_wait"] == 120 * 60


def test_a_plan_row_with_since_validates():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(x.read_text()) for x in (CORE / "schemas" / "records").glob("*.json")]
    reg = referencing.Registry().with_resources([(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((CORE / "schemas" / "records" / "status.json").read_text())
    v = jsonschema.Draft202012Validator(s, registry=reg)
    data = json.loads(json.dumps(s["examples"][0]))
    data["plans"] = [{"slug": "pricing", "version": 2, "status": "waiting", "since": "2026-12-30T08:00:00Z"}]
    v.validate(data)
    data["plans"][0]["since"] = "yesterday"
    assert list(v.iter_errors(data))
