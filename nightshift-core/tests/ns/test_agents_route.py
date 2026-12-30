"""A role reached by the coordinator route: `agents set --thread coordinator` (switch-on-fixes gap 6)."""

import json
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SKILL = CORE / "skill" / "nightshift-core"


def _agents_validator():
    jsonschema = pytest.importorskip("jsonschema")
    from referencing import Registry, Resource
    schemas = [json.loads(p.read_text()) for p in (CORE / "schemas" / "records").glob("*.json")]
    registry = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in schemas])
    agents = next(s for s in schemas if s["$id"].endswith("/agents.json"))
    return jsonschema.Draft202012Validator(agents, registry=registry)


def test_agents_set_coordinator_route_is_accepted_and_validates(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "orchestrator", "--thread", "coordinator",
                    "--model", "opus")
    assert code == 0, out
    assert out == {"ok": True, "command": "agents set", "role": "orchestrator", "thread": "coordinator",
                   "lead_number": 1}
    code, out = run("--role", "orchestrator", "agents", "set", "dev-lead", "--thread", "cmsg_01Lead",
                    "--model", "opus", "--factory", "development", "--kind", "lead")
    assert code == 0, out

    data = json.loads((ns_root / "status/agents.json").read_text())
    assert {a["role"]: a["thread"] for a in data["agents"]} == {"orchestrator": "coordinator",
                                                                "dev-lead": "cmsg_01Lead"}
    errors = [e.message for e in _agents_validator().iter_errors(data)]
    assert errors == []
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "agents")
    assert code == 0, out


@pytest.mark.parametrize("bad", ["Coordinator", "coordinator-1", "orchestrator", "thread_01X", ""])
def test_agents_set_refuses_other_routes(run, ns_root, bad):
    code, out = run("--role", "orchestrator", "agents", "set", "orchestrator", "--thread", bad, "--model", "opus")
    assert code == 2, out
    assert not (ns_root / "status/agents.json").exists() or "orchestrator" not in (
        ns_root / "status/agents.json").read_text()


def test_schema_refuses_other_routes():
    entry = {"role": "orchestrator", "kind": "orchestrator", "factory": None, "thread": "somewhere",
             "model": "opus", "lead_number": 1, "standing": True, "state": "running",
             "last_seen": "2026-12-30T10:00:00Z"}
    data = {"skill": "0.1.0", "written_at": "2026-12-30T10:00:00Z", "agents": [entry]}
    assert list(_agents_validator().iter_errors(data))
    entry["thread"] = "coordinator"
    assert [e.message for e in _agents_validator().iter_errors(data)] == []


def _fill(text, **values):
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def test_schedule_run_prompt_uses_the_coordinator_route():
    template = (SKILL / "templates" / "schedule-run.md").read_text()
    prompt = _fill(template, schedule_id="project:orchestrator:08:00", role="orchestrator",
                   purpose="the orchestrator's morning check", root="/files/nightshift")
    prompt = prompt.split("-->", 1)[1]  # the comment above is for the orchestrator, not the run
    assert "{" not in prompt.replace("<the current time, UTC>", "")
    step3 = next(line for line in prompt.splitlines() if line.startswith("3. "))
    assert "`thread` is `coordinator`" in step3
    assert "send with `message_coordinator`" in step3
    assert "Otherwise send that thread with `message_thread`" in step3
    assert "Scheduled wake project:orchestrator:08:00" in step3


def test_actions_answers_name_the_coordinator_route():
    text = (SKILL / "actions.md").read_text()
    answers = text.split("## Answers", 1)[1].split("\n## ", 1)[0]
    line = next(l for l in answers.splitlines() if "`coordinator`" in l)
    assert "message_coordinator" in line
