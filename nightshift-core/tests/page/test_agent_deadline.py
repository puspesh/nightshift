"""core-follow-ups-3 T2: a transitory agent's brief deadline in agents.json (acceptance check 2).

``agents set --deadline`` stores it for a worker, reviewer or validator and refuses it for a long-running
kind; a later ``agents set`` without the flag keeps it; page.json's health ``limit`` for that agent is the
seconds from ``started_at`` to ``deadline``, null without one, and ``status rebuild`` names such an agent
in its notes. Every value is made up.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import ns
from nslib import records

NOW = "2026-12-30T09:00:00Z"
LATER = "2026-12-30T11:00:00Z"
SCHEMAS = Path(__file__).resolve().parents[2] / "schemas" / "records"


@pytest.fixture
def root(ns_root):
    (ns_root / "nightshift.yaml").write_text("time_zone: UTC\nthreads_max: 6\nfactories: [website]\n")
    (ns_root / "status").mkdir()
    (ns_root / "status/waiting.json").write_text(json.dumps(
        {"written_at": NOW, "items": [], "plan_prs": [], "pending_checks": [], "queued": []}))
    return ns_root


def run(root, capsys, *args, now=NOW):
    code = ns.main(["--root", str(root), "--role", "orchestrator", "--now", now, *[str(a) for a in args]])
    return code, json.loads(capsys.readouterr().out.strip())


def agents_set(root, capsys, role, kind, thread="cmsg_01ExampleA", *extra, now=NOW):
    return run(root, capsys, "agents", "set", role, "--thread", thread, "--model", "opus", "--factory", "website",
               "--kind", kind, *extra, now=now)


def entry(root, role):
    return next(a for a in json.loads((root / "status/agents.json").read_text())["agents"] if a["role"] == role)


def health(page, role):
    return next(a for a in page["health_inputs"]["agents"] if a["role"] == role)


def rebuild(root, capsys, now=NOW):
    code, out = run(root, capsys, "status", "rebuild", "--only", "page", now=now)
    return code, out, json.loads((root / "status/page.json").read_text())


def validate_agents(root):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources([(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    schema = json.loads((SCHEMAS / "agents.json").read_text())
    data = json.loads((root / "status/agents.json").read_text())
    jsonschema.Draft202012Validator(schema, registry=reg).validate(data)
    return jsonschema, reg, schema, data


def test_a_worker_keeps_its_deadline_and_the_page_limit_runs_to_it(root, capsys):
    code, out = agents_set(root, capsys, "coder-1", "worker", "cmsg_01ExampleA", "--deadline", "2026-12-30T17:00:00Z")
    assert code == 0, out
    assert entry(root, "coder-1")["deadline"] == "2026-12-30T17:00:00Z"
    # A later set without the flag (a new thread, a new model) keeps it.
    assert agents_set(root, capsys, "coder-1", "worker", "cmsg_01ExampleB", now=LATER)[0] == 0
    e = entry(root, "coder-1")
    assert e["deadline"] == "2026-12-30T17:00:00Z" and e["started_at"] == LATER
    validate_agents(root)
    code, out, page = rebuild(root, capsys, LATER)
    assert code == 0, out
    assert health(page, "coder-1")["limit"] == 6 * 3600  # from started_at (11:00) to the deadline (17:00)
    assert not any("coder-1" in n for n in out.get("notes") or [])
    # A new deadline replaces it.
    agents_set(root, capsys, "coder-1", "worker", "cmsg_01ExampleB", "--deadline", "2026-12-30T12:30:00Z", now=LATER)
    assert health(rebuild(root, capsys, LATER)[2], "coder-1")["limit"] == 90 * 60


def test_without_a_deadline_the_limit_is_null_and_the_rebuild_says_so(root, capsys):
    # Existing calls without the flag keep working.
    assert agents_set(root, capsys, "code-reviewer", "reviewer")[0] == 0
    assert agents_set(root, capsys, "web-lead", "lead", "cmsg_01ExampleL")[0] == 0
    assert "deadline" not in entry(root, "code-reviewer")
    code, out, page = rebuild(root, capsys)
    assert code == 0, out
    assert health(page, "code-reviewer")["limit"] is None
    assert health(page, "web-lead")["limit"] == 93600  # long-running kinds keep the fixed limit
    named = [n for n in out["notes"] if "has no deadline" in n]
    assert len(named) == 1 and named[0].startswith("code-reviewer ")


def test_a_deadline_before_the_start_gives_a_zero_limit(root, capsys):
    agents_set(root, capsys, "validator-1", "validator", "cmsg_01ExampleV", "--deadline", "2026-12-30T08:00:00Z")
    assert health(rebuild(root, capsys)[2], "validator-1")["limit"] == 0


@pytest.mark.parametrize("role,kind", [("web-lead", "lead"), ("steward", "steward")])
def test_a_long_running_kind_with_a_deadline_exits_2(root, capsys, role, kind):
    code, out = agents_set(root, capsys, role, kind, "cmsg_01ExampleS", "--deadline", "2026-12-30T17:00:00Z")
    assert code == 2 and "deadline" in out["error"]["message"], out
    assert not (root / "status/agents.json").is_file() or all(
        a["role"] != role for a in json.loads((root / "status/agents.json").read_text())["agents"])


def test_a_deadline_that_isnt_a_time_exits_2(root, capsys):
    code, out = agents_set(root, capsys, "coder-2", "worker", "cmsg_01ExampleC", "--deadline", "tomorrow")
    assert code == 2 and "ISO time" in out["error"]["message"], out


def test_the_schema_refuses_a_deadline_on_a_long_running_kind(root, capsys):
    agents_set(root, capsys, "web-lead", "lead", "cmsg_01ExampleL")
    jsonschema, reg, schema, data = validate_agents(root)
    data["agents"][0]["deadline"] = "2026-12-30T17:00:00Z"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(schema, registry=reg).validate(data)
    assert records.LONG_RUNNING == ("lead", "steward", "orchestrator")
