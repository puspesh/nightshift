"""The route word is only for roles with no thread of their own (core-follow-ups T2, check 2).

`agents set --thread coordinator` exits 3 for a lead, worker, reviewer, validator or steward,
which each run in a thread of their own (the steward is a standing thread), naming the rule in
actions.md. The orchestrator may take it; a role with no kind yet must be given one first.
Existing rows are left as they are.
"""
import json

import pytest

ROOT_ACTIONS = "actions.md, \"Answers\""


def agents(ns_root):
    p = ns_root / "status/agents.json"
    return {a["role"]: a for a in json.loads(p.read_text())["agents"]} if p.is_file() else {}


@pytest.mark.parametrize("role, extra", [
    ("dev-lead", ["--factory", "development", "--kind", "lead"]),
    ("coder-1", ["--factory", "development", "--kind", "worker"]),
    ("reviewer-1", ["--factory", "development", "--kind", "reviewer"]),
    ("validator-1", ["--kind", "validator"]),
    ("steward", []),
])
def test_route_word_is_refused_for_roles_with_their_own_thread(run, ns_root, role, extra):
    code, out = run("--role", "orchestrator", "agents", "set", role, "--thread", "coordinator", "--model", "opus",
                    *extra)
    assert code == 3, out
    assert ROOT_ACTIONS in out["error"]["message"] and "thread of its own" in out["error"]["message"]
    assert role not in agents(ns_root)


def test_route_word_is_accepted_for_the_orchestrator(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "orchestrator", "--thread", "coordinator", "--model",
                    "opus")
    assert code == 0, out
    assert agents(ns_root)["orchestrator"]["thread"] == "coordinator"


def test_a_role_with_no_kind_is_asked_for_its_kind_first(run, ns_root):
    # A role with no kind yet can't be recorded at all until it has one (exit 2), so the guard
    # never stands in its way; once it has a kind above, the route word is refused.
    code, out = run("--role", "orchestrator", "agents", "set", "helper-1", "--thread", "coordinator", "--model", "opus")
    assert code == 2 and "give --kind" in out["error"]["message"], out


def test_the_same_roles_take_a_thread_id(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "dev-lead", "--thread", "cmsg_01Lead", "--model",
                    "opus", "--factory", "development", "--kind", "lead")
    assert code == 0, out


def test_an_existing_row_moved_to_the_route_word_is_refused_and_left_as_it_is(run, ns_root):
    code, out = run("--role", "orchestrator", "agents", "set", "coder-1", "--thread", "cmsg_01Coder", "--model",
                    "opus", "--factory", "development", "--kind", "worker")
    assert code == 0, out
    before = agents(ns_root)["coder-1"]
    code, out = run("--role", "orchestrator", "agents", "set", "coder-1", "--thread", "coordinator", "--model", "opus")
    assert code == 3, out
    assert agents(ns_root)["coder-1"] == before


def test_a_row_written_before_the_guard_stays(run, ns_root):
    (ns_root / "status").mkdir(exist_ok=True)
    row = {"role": "helper", "kind": "worker", "factory": None, "thread": "coordinator", "model": "opus",
           "standing": False, "state": "running", "last_seen": "2026-12-30T10:00:00Z",
           "started_at": "2026-12-30T10:00:00Z"}
    (ns_root / "status/agents.json").write_text(json.dumps({"agents": [row]}))
    code, out = run("--role", "orchestrator", "status", "rebuild", "--only", "agents")
    assert code == 0, out
    assert agents(ns_root)["helper"]["thread"] == "coordinator"
