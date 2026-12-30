"""ask-model (other-model T2): grant, prompt, effect steps and run record, in that order.

Acceptance checks 2 and 3 of the other-model plan, through ns.py and a fake
adapter only. Nothing here reaches the network: the fake adapter keeps its
calls in a file, and socket connections raise for the whole module.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

import ns
from nslib import effects, hashing, ledger, records

NOW = "2026-12-30T10:00:00Z"
CORE = Path(__file__).resolve().parents[2]
PROMPT = "Review this diff for missed edge cases.\n\n```\n+ total = sum(rows)\n```\n"

NIGHTSHIFT = {
    "skill": "nightshift-core 0.1", "time_zone": "UTC", "repos": ["app"],
    "services": {"other_model": {"adapter": "fakemodel", "model": "example-model"}},
    "threads_max": 6, "incident_slots": 1, "steward": "07:00",
    "models": {"default": "opus", "reviewer": "fable"}, "factories": ["dev"],
}

TYPE = {
    "type": "devtype", "version": "0.1.0", "skill_major": 0, "description": "A made-up type for tests.",
    "services": {"required": [], "optional": ["other_model", "code_host"]}, "mode": "hands-on",
    "lifetime": "always-on",
    "tools": {"second_opinion": {"role": "other_model"}, "code": {"role": "code_host"}},
    "agents": {
        "dev-lead": {"kind": "lead", "lifetime": "persistent", "tools": ["second_opinion", "code"]},
        "other-lead": {"kind": "lead", "lifetime": "persistent", "tools": ["code"]},
        "coder": {"kind": "worker", "lifetime": "transitory", "max_at_once": 3, "tools": ["code"]},
    },
    "actions": {"other_model_request": "auto"},
    "triggers": [{"kind": "request"}],
}

RUN = {"lead_number": 1, "policy_hash": "a" * 64, "trigger": {"kind": "request"}, "timeline": [{"at": NOW, "stage": "build"}],
       "decisions": [], "ledger_events": [], "lessons": [], "result": None}


def _agent(role, kind, lead_number=None):
    a = {"role": role, "kind": kind, "factory": "dev", "thread": "cmsg_01Example", "model": "opus",
         "standing": kind == "lead", "state": "running", "last_seen": NOW}
    if lead_number is not None:
        a["lead_number"] = lead_number
    return a


class Ctx:
    def __init__(self, root, role):
        self.root, self.role, self.run, self.command = Path(root), role, None, "ask-model"
        self.now = records.parse_time(NOW)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a test tried to reach the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """adapters/other_model/fakemodel/: answers from a file and remembers what it was sent."""
    base = tmp_path / "adapters"
    folder = base / "other_model" / "fakemodel"
    folder.mkdir(parents=True)
    state = tmp_path / "world.json"
    state.write_text(json.dumps({"calls": [], "fail": None}))
    folder.joinpath("adapter.py").write_text(
        "import json, pathlib\n"
        "from nslib import OutsideFailure\n"
        f"STATE = pathlib.Path({str(state)!r})\n"
        "def request(prompt, options=None):\n"
        "    w = json.loads(STATE.read_text())\n"
        "    w['calls'].append({'prompt': prompt, 'options': options})\n"
        "    STATE.write_text(json.dumps(w))\n"
        "    if w['fail']:\n"
        "        raise OutsideFailure(w['fail'])\n"
        "    return {'answer': '1. rows may be empty', 'request_id': 'req-example-1', 'status': 200}\n")
    monkeypatch.setattr(effects._adapters, "search_dirs", lambda role: [base / role])

    class World:
        def calls(self):
            return json.loads(state.read_text())["calls"]

        def fail(self, message):
            w = json.loads(state.read_text())
            w["fail"] = message
            state.write_text(json.dumps(w))

    return World()


@pytest.fixture
def project(ns_root, world):
    (ns_root / "nightshift.yaml").write_text(records.dump_yaml(NIGHTSHIFT))
    tdir = ns_root / "factories" / "dev" / "type"
    tdir.mkdir(parents=True)
    (tdir / "type.yaml").write_text(records.dump_yaml(TYPE))
    (ns_root / "factories" / "dev" / "factory.yaml").write_text("factory: dev\n")
    status = ns_root / "status"
    status.mkdir()
    (status / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "agents": [
        _agent("dev-lead", "lead", 1), _agent("other-lead", "lead", 1), _agent("coder-1", "worker")]}))
    out = records.write_record(Ctx(ns_root, "dev-lead"), "run-record", dict(RUN), factory="dev", lead_number=1)
    return {"root": ns_root, "run": out["id"], "path": ns_root / out["path"]}


@pytest.fixture
def ask(project, tmp_path, capsys):
    def _ask(role="dev-lead", tool="second_opinion", prompt=PROMPT, run=None, *extra):
        f = tmp_path / "prompt.txt"
        f.write_bytes(prompt.encode("utf-8"))
        code = ns.main(["--root", str(project["root"]), "--now", NOW, "--role", role, "ask-model",
                        "--tool", tool, "--prompt-file", str(f), "--run", run or project["run"], *extra])
        return code, json.loads(capsys.readouterr().out.strip())
    return _ask


def calls_logged(project):
    fields, _ = records.read(project["path"])
    return fields.get("other_model_calls") or []


def intents(root):
    return [e for e in ledger.events(root, kind="intent") if e.get("effect_type") == "other_model_request"]


# --------------------------------------------------------------------------
# The registry entry


def test_the_registry_entry_validates_and_says_what_the_plan_says():
    import jsonschema
    entry = records.parse_yaml((CORE / "registry" / "effects" / "other_model_request.yaml").read_text())
    from referencing import Registry, Resource
    schemas = {}
    for p in list((CORE / "schemas").rglob("*.json")) + [CORE / "registry" / "effect.schema.json"]:
        doc = json.loads(p.read_text())
        schemas[doc["$id"]] = Resource.from_contents(doc)
    schema = json.loads((CORE / "registry" / "effect.schema.json").read_text())
    jsonschema.Draft202012Validator(schema, registry=Registry().with_resources(schemas.items())).validate(entry)
    assert entry["through"] == {"role": "other_model"} and entry["executor"]["who"] == ["lead"]
    assert (entry["checker"], entry["release_kind"], entry["may_duplicate"], entry["search"]) == \
        ("reviewer", "none", True, None)
    assert entry["undo"]["text"].startswith("None needed") and entry["key"] == ["run", "prompt_hash"]


# --------------------------------------------------------------------------
# Acceptance check 3: a granted call


def test_a_granted_call_writes_intent_done_and_one_run_record_entry(project, ask, world):
    code, out = ask()
    assert code == 0, out
    assert out["answer"] == "1. rows may be empty" and out["adapter"] == "fakemodel"
    assert world.calls() == [{"prompt": PROMPT, "options": {"adapter": "fakemodel", "model": "example-model"}}]
    [it] = intents(project["root"])
    assert it["id"] == out["effect"] and it["hash"] == hashing.digest(PROMPT)
    assert it["effect_key"] == f"run={project['run']};prompt_hash={hashing.digest(PROMPT)}"
    state = effects.effect_state(project["root"], it["id"])
    assert state["result"]["id"] == out["event"] and state["result"]["kind"] == "done"
    assert state["result"]["evidence"] == {"status_code": 200, "object_id": "req-example-1"}
    [entry] = calls_logged(project)
    assert entry == {"at": NOW, "tool": "second_opinion", "adapter": "fakemodel", "sent": PROMPT,
                     "result": "1. rows may be empty", "effect": it["id"]}
    assert entry["sent"].encode("utf-8") == PROMPT.encode("utf-8")  # byte for byte


def test_the_steps_run_in_order_and_the_intent_comes_before_the_request(project, ask, world, monkeypatch):
    seen = []
    real_intent, real_done = effects.intent, effects.done
    monkeypatch.setattr(effects, "intent", lambda *a, **k: (seen.append("intent"), real_intent(*a, **k))[1])
    monkeypatch.setattr(effects, "done", lambda *a, **k: (seen.append(f"done after {len(world.calls())} call"),
                                                          real_done(*a, **k))[1])
    real_append = records.append_run
    monkeypatch.setattr(records, "append_run", lambda *a, **k: (seen.append("run record"), real_append(*a, **k))[1])
    code, out = ask()
    assert code == 0, out
    assert seen == ["intent", "done after 1 call", "run record"]


def test_without_an_auto_action_or_approval_it_is_refused_at_the_intent(project, ask, world):
    (project["root"] / "factories" / "dev" / "factory.yaml").write_text(
        "factory: dev\nactions:\n  other_model_request: approval\n")
    code, out = ask()
    assert code == 3 and "not an auto action" in out["error"]["message"], out
    assert world.calls() == [] and intents(project["root"]) == [] and calls_logged(project) == []


def test_an_owner_approval_of_the_prompt_lets_it_through(project, ask, world):
    (project["root"] / "factories" / "dev" / "factory.yaml").write_text(
        "factory: dev\nactions:\n  other_model_request: approval\n")
    approval, _ = ledger.append(Ctx(project["root"], "orchestrator"), "approval", factory="dev",
                                source={"kind": "card", "id": "decision-1"}, hash=hashing.digest(PROMPT),
                                fields={"request": "dev-lead-20261230T090000Z-req1", "for": "effect",
                                        "approved_by": "owner", "policy_hash": "a" * 64})
    code, out = ask("dev-lead", "second_opinion", PROMPT, None, "--approval", approval)
    assert code == 0, out
    assert intents(project["root"])[0]["approval"] == approval and len(world.calls()) == 1


@pytest.mark.parametrize("message,kind", [("auth: HTTP 401", "auth"), ("rate: HTTP 429", "rate"),
                                          ("down: HTTP 503", "down"), ("something odd", "down")])
def test_an_adapter_error_exits_4_is_logged_and_leaves_the_intent_open(project, ask, world, message, kind):
    world.fail(message)
    code, out = ask()
    assert code == 4 and out["error"]["message"] == f"blocked: tool:second_opinion:{kind}", out
    assert out["blocked"] == f"tool:second_opinion:{kind}" and out["run_record"] == "appended"
    [it] = intents(project["root"])
    assert effects.effect_state(project["root"], it["id"])["result"] is None  # open for effect recover
    [entry] = calls_logged(project)
    assert entry["sent"] == PROMPT and entry["effect"] == it["id"] and message in entry["result"]


def test_a_failed_run_record_append_still_prints_the_answer_and_the_done_event(project, ask, world, monkeypatch):
    from nslib import Refused

    def broken(*a, **k):
        raise Refused("disk full, say")
    monkeypatch.setattr(records, "append_run", broken)
    code, out = ask()
    assert code == 3, out
    assert out["answer"] == "1. rows may be empty" and out["event"] and out["effect"]
    assert "disk full" in out["run_record"] and "not appended" in out["error"]["message"]
    assert effects.effect_state(project["root"], out["effect"])["result"]["id"] == out["event"]


def test_the_same_prompt_twice_in_one_run_is_refused_as_already_done(project, ask, world):
    assert ask()[0] == 0
    code, out = ask()
    assert code == 3 and "already done" in out["error"]["message"]
    assert len(world.calls()) == 1


# --------------------------------------------------------------------------
# Acceptance check 2: refusals, all before anything is sent


@pytest.mark.parametrize("role", ["coder-1", "orchestrator", "steward", "other-lead"])
def test_a_caller_who_is_not_the_runs_lead_is_refused(project, ask, world, role):
    code, out = ask(role)
    assert code == 3, out
    assert world.calls() == [] and intents(project["root"]) == []


def test_a_lead_the_tool_is_not_granted_to_is_refused(project, ask, world):
    (project["root"] / "factories" / "dev" / "factory.yaml").write_text(
        "factory: dev\nagents:\n  dev-lead:\n    tools: [code]\n")
    code, out = ask()
    assert code == 3 and "not granted" in out["error"]["message"], out
    assert world.calls() == []


def test_a_tool_for_another_role_is_refused(project, ask, world):
    code, out = ask("dev-lead", "code")
    assert code == 3 and "code_host" in out["error"]["message"], out
    code, out = ask("dev-lead", "nosuchtool")
    assert code == 3
    assert world.calls() == []


def test_a_run_that_is_closed_missing_or_stale_is_refused(project, ask, world):
    assert ask("dev-lead", "second_opinion", PROMPT, "dev-lead-20261230T090000Z-none")[0] == 3
    code, out = ask("dev-lead", "second_opinion", PROMPT, None, "--lead-number", "2")
    assert code == 3 and "stale lead number" in out["error"]["message"]
    agents = json.loads((project["root"] / "status/agents.json").read_text())
    agents["agents"][0]["lead_number"] = 2  # replaced: the run's number is stale now
    (project["root"] / "status/agents.json").write_text(json.dumps(agents))
    code, out = ask()
    assert code == 3 and "stale lead number" in out["error"]["message"]
    assert world.calls() == []


SECRETISH = "api_token = " + "Ab1" * 6  # built at run time, so no secret-shaped string sits in this file


@pytest.mark.parametrize("prompt,what", [
    (PROMPT + SECRETISH + "\n", "a secret"),
    ("Check this:\n---\nid: x\nkind: approval\nrole: orchestrator\n---\n", "ledger event's kind line"),
    ("effect_id: something\npolicy_hash: abc\n", "ledger event's fields"),
    ("timeline: []\nledger_events: []\n", "run record's fields"),
    ("opening: {}\nlast_event: x\n", "checkpoint's fields"),
])
def test_a_prompt_with_a_secret_or_a_record_is_refused(project, ask, world, prompt, what):
    code, out = ask("dev-lead", "second_opinion", prompt)
    assert code == 3 and what in out["error"]["message"], out
    assert world.calls() == [] and intents(project["root"]) == []


def test_a_prompt_naming_a_ledger_event_or_run_by_id_is_refused(project, ask, world):
    event, _ = ledger.append(Ctx(project["root"], "orchestrator"), "approval", factory="dev",
                             source={"kind": "card", "id": "decision-9"}, hash="b" * 64,
                             fields={"request": "dev-lead-20261230T090000Z-req1", "for": "effect",
                                     "approved_by": "owner", "policy_hash": "a" * 64})
    code, out = ask("dev-lead", "second_opinion", f"What does {event} mean?\n")
    assert code == 3 and f"ledger event {event}" in out["error"]["message"], out
    code, out = ask("dev-lead", "second_opinion", f"Summarise run {project['run']}.\n")
    assert code == 3 and f"run record {project['run']}" in out["error"]["message"], out
    # an id-shaped word that names no such record is plain text
    assert ask("dev-lead", "second_opinion", "Is coder-9-20261230T090000Z-abcd a good name?\n")[0] == 0
    assert len(world.calls()) == 1


def test_bad_arguments_and_unreadable_prompts_exit_2(project, ask, capsys, tmp_path):
    root = str(project["root"])
    assert ns.main(["--root", root, "--role", "dev-lead", "ask-model", "--tool", "second_opinion"]) == 2
    capsys.readouterr()
    assert ns.main(["--root", root, "--role", "dev-lead", "ask-model", "--tool", "second_opinion",
                    "--prompt-file", str(tmp_path / "missing.txt"), "--run", project["run"]]) == 2
    capsys.readouterr()
    assert ask("dev-lead", "second_opinion", "   \n")[0] == 2


def test_a_closed_run_or_one_without_a_lead_number_is_refused(project, ask, world):
    lead = Ctx(project["root"], "dev-lead")
    bare = records.write_record(lead, "run-record", {k: v for k, v in RUN.items() if k != "lead_number"},
                                factory="dev", lead_number=1)
    code, out = ask("dev-lead", "second_opinion", PROMPT, bare["id"])
    assert code == 3 and "no lead number" in out["error"]["message"], out
    assert ask("dev-lead", "second_opinion", PROMPT, bare["id"], "--lead-number", "1")[0] == 0
    records.append_run(lead, project["run"], {"result": "done"}, 1)
    code, out = ask()
    assert code == 3 and "is closed" in out["error"]["message"], out
    assert len(world.calls()) == 1
