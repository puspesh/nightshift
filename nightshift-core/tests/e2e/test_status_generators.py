"""S2 end to end: a merge and its check, seen in status/flow.json and status/releases.json
(status-generators, acceptance check 9), from the packaged skill.

From the unpacked zip, on a project set up with ``/factory init`` and ``/factory new development``
(test_scenario.py), the lead merges two approved PRs into the base branch. The first deployed, so its
done evidence holds a ``deploy`` field; the second didn't. Then ``status rebuild``:

1. before the reviewer's check, both merges are in the flow's ``live`` stage, and only the deployed one is
   a release, with a P-number and its check ``waiting``;
2. after the reviewer's ``verified`` check, ``live`` holds only the second merge and counts the first as
   finished, and the release keeps its P-number with the check ``verified``;
3. a rebuild with nothing new leaves releases.json as it was and gives no number.

The code host is fake_gh.py behind the real adapter; every id is made up.
"""

from __future__ import annotations

import pytest

from e2e_support import ADDRESS, BASE, Project, build_and_unpack
from test_scenario import LEAD, code, hash_of, init, new_factory, open_branch_pr

DEPLOY = "dpl_example1"


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    new_factory(p)
    p.ok("orchestrator", "agents", "set", "code-reviewer", "--thread", "cmsg_01Examplecodereviewer",
         "--model", "fable", "--factory", "dev", "--kind", "reviewer")
    p.ok("orchestrator", "agents", "set", "coder-1", "--thread", "cmsg_01Examplecoder1",
         "--model", "opus", "--factory", "dev", "--kind", "worker")
    return p


def merge(p: Project, n: int, deploy: str | None) -> dict:
    """An approved merge done by the lead, with a deploy in its evidence when the repo deployed it."""
    pr = open_branch_pr(p, "coder-1", f"task/change-{n}", f"Change {n}", f"Change {n}")
    head = pr["head_sha"]
    content = hash_of(p, head)
    rid = p.request(LEAD, {"kind": "approval", "short": f"Merge PR {pr['number']}", "for": "merge",
                           "what": f"Merge PR {pr['number']} at {head}", "hash": content,
                           "effect_type": "merge_code_pr", "evidence": [f"pr:{pr['number']}", pr["url"]],
                           "undo": "a revert PR", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    p.ask_owner(rid, content)
    approval = p.owner_approves(rid, "merge", content, factory="dev")
    intent = p.ok(LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev",
                  "--key", f"repo={ADDRESS},pr={pr['number']},head_commit={head}",
                  "--content-hash", content, "--approval", approval)["intent"]
    merged = code(p, LEAD, "merge", "--repo", ADDRESS, "--pr", pr["number"], "--expected-head", head,
                  "--intent", intent)
    evidence = ["--set", f"merge_sha={merged['merge_sha']}", "--set", f"content_hash={content}",
                "--set", f"url={merged['url']}"] + (["--set", f"deploy={deploy}"] if deploy else [])
    assert p.ok(LEAD, "effect", "done", intent, *evidence)["content_matches"] is True
    return {"pr": pr, "head": head, "intent": intent, "approval": approval, "merge_sha": merged["merge_sha"]}


def rebuild(p: Project) -> dict:
    return p.ok("orchestrator", "status", "rebuild")


def live(p: Project) -> dict:
    flow = p.json("status/flow.json")
    assert set(flow) >= {"stages", "bottleneck", "factories"}
    return flow["stages"]["live"], flow["factories"]["dev"]["stages"]["live"]


def test_a_merge_and_its_check_show_in_flow_and_releases(running):
    p = running
    deployed = merge(p, 1, DEPLOY)
    plain = merge(p, 2, None)

    # 1. Both merges are live (done, check pending); only the deployed one is a release.
    out = rebuild(p)
    assert {"status/flow.json", "status/releases.json"} <= set(out["written"]), out
    assert len(out["numbered"]) == 1
    number = out["numbered"][0]
    every, dev = live(p)
    assert every["count"] == 2 and dev["count"] == 2 and dev["finished_24h"] == 0
    rel = p.json("status/releases.json")["releases"]
    assert [(r["number"], r["effect"], r["kind"], r["factory"]) for r in rel] == \
        [(number, deployed["intent"], "deploy", "dev")]
    assert rel[0]["approval"] == deployed["approval"] and rel[0]["check"]["state"] == "waiting"
    assert rel[0]["short"] == f"merge_code_pr pr {deployed['pr']['number']}"
    assert p.ok("orchestrator", "number", "find", number)["for"] == deployed["intent"]

    # 2. The reviewer checks the deployed merge: it leaves live, and the release shows the check.
    assert code(p, LEAD, "merge-check", "--repo", ADDRESS, "--pr", deployed["pr"]["number"],
                "--reviewed", deployed["head"])["matches"] is True
    p.ok("code-reviewer", "effect", "check", deployed["intent"], "--result", "verified",
         "--set", f"merge_sha={deployed['merge_sha']}", "--set", "merged_head_is_reviewed=true")
    out = rebuild(p)
    assert {"status/flow.json", "status/releases.json"} <= set(out["written"]), out
    assert out.get("numbered", []) == []
    every, dev = live(p)
    assert dev["count"] == 1 and dev["finished_24h"] == 1 and every["count"] == 1
    rel = p.json("status/releases.json")["releases"]
    assert [(r["number"], r["effect"]) for r in rel] == [(number, deployed["intent"])]
    assert rel[0]["check"]["state"] == "verified" and rel[0]["check"]["event"]

    # 3. Nothing new: releases.json isn't rewritten and no number is given. flow.json holds waits counted
    # from the clock, which moves a second on every call here, so only its counts are compared.
    before = (p.root / "status/releases.json").read_text()
    out = rebuild(p)
    assert "status/releases.json" in out.get("unchanged", []), out
    assert out.get("numbered", []) == []
    assert (p.root / "status/releases.json").read_text() == before
    every, dev = live(p)
    assert dev["count"] == 1 and dev["finished_24h"] == 1
    assert plain["intent"] not in str(p.json("status/releases.json"))


def test_only_the_orchestrator_runs_the_generators(running):
    p = running
    merge(p, 1, DEPLOY)
    for role in (LEAD, "code-reviewer", "steward"):
        for args in (("flow",), ("releases",), ("status", "rebuild")):
            code_, out = p.run(role, *args)
            assert code_ == 3, (role, args, out)
    assert not (p.root / "status" / "releases.json").exists()
    assert [e for e in p.events() if e["kind"] == "numbered"] == []
