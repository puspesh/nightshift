"""S11 end to end: one steward day with every new duty, from the packaged skill (plan steward-full, check 8).

From the unpacked zip, on a project set up with ``/factory init`` and ``/factory new development``
(test_scenario.py), with the shared fake code host (fake_gh.py):

- a stale doc: a context doc watching ``event:change``, verified before the factory's changes;
- a work proposal: one merge whose check failed in the last day;
- an auto proposal: then 10 merges in a row, each approved by the owner and verified;
- a cleanup: an old branch no task names, beside an old default branch and an old base branch,
  which are protected and never listed (decision D3).

One ``steward run`` follows. Every file it wrote is listed and each is a steward-owned file, a
request or an intake proposal; no file is changed or removed outside those, and nothing on the
code host is deleted. The two reading checks follow: no vendor names in the new code, and the
secrets scan passes.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys

import pytest

from e2e_support import ADDRESS, BASE, CORE, Project, build_and_unpack, fake_gh, fm
from test_scenario import LEAD, hash_of, init, new_factory, open_branch_pr

SKILL = CORE / "skill" / "nightshift-core"
OLD = "2026-12-01T09:00:00Z"  # 29 days before the run
REVIEWER = "reviewer-1"
STEWARD_OWNED = re.compile(r"^(steward/[^/]+|context/INDEX\.md|AUDIT\.md|agents/steward/.+)$")


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    new_factory(p)
    return p


def snapshot(p: Project) -> dict:
    return {f.relative_to(p.root).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in p.root.rglob("*") if f.is_file()}


def merge_effect(p: Project, n: int, result: str) -> str:
    """One merge the owner approved: its PR, intent, done and check, as the lead writes them."""
    pr = open_branch_pr(p, LEAD, f"task/example-t{n}", f"T{n}: example", f"T{n} work")
    n, head = pr["number"], pr["head_sha"]
    content = hash_of(p, head)
    rid = p.request(LEAD, {"kind": "approval", "short": f"Merge PR {n}", "for": "merge",
                           "what": f"Merge PR {n}", "hash": content, "effect_type": "merge_code_pr",
                           "evidence": [f"pr:{n}"], "undo": "a revert PR",
                           "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    p.ask_owner(rid, content)
    approval = p.owner_approves(rid, "merge", content, factory="dev")
    key = f"repo={ADDRESS},pr={n},head_commit={head}"
    intent = p.ok(LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev", "--key", key,
                  "--content-hash", content, "--approval", approval)["intent"]
    p.ok(LEAD, "effect", "done", intent, "--set", f'merge_sha="{head}"')
    p.ok(REVIEWER, "effect", "check", intent, "--result", result, "--set", "note=read the base branch back")
    return intent


def old_branches(state):
    """Old commits on the default branch, the base branch and one branch no task names."""
    state["now"] = OLD
    for branch in ("main", BASE):
        fake_gh.push(state, ADDRESS, branch, f"old work on {branch}")
    fake_gh.push(state, ADDRESS, "spike/old-idea", "an idea nobody took", start="main")


def test_a_steward_day_writes_only_its_own_files_requests_and_proposals(running):
    p = running
    p.ok("orchestrator", "agents", "set", REVIEWER, "--thread", "cmsg_01ExampleReviewer", "--model", "fable",
         "--factory", "dev", "--kind", "reviewer")
    p.gh_do(old_branches)
    (p.root / "factories/dev/context").mkdir(parents=True, exist_ok=True)
    (p.root / "factories/dev/context/env.md").write_text(fm({
        "owner": LEAD, "kind": "reference", "read_by": ["dev-*"], "watch": ["event:change"],
        "verified_against": "2026-12-01"}, "# Env\n\nHow the factory's environment is set up."))
    merge_effect(p, 1, "failed")
    for n in range(2, 12):
        merge_effect(p, n, "verified")

    before = snapshot(p)
    p.gh_do(lambda s: s.update(calls=[]))
    out = p.ok("steward", "steward", "run")
    after = snapshot(p)

    # Every file the run wrote, by kind; nothing outside them changed or went away.
    written = sorted(k for k in after if k not in before)
    changed = sorted(k for k in after if k in before and after[k] != before[k])
    assert [k for k in before if k not in after] == []
    kinds = {}
    for rel in written + changed:
        if STEWARD_OWNED.match(rel):
            kinds.setdefault("steward", []).append(rel)
        elif re.match(r"^requests/[^/]+\.md$", rel) and rel not in before:
            kinds.setdefault("request", []).append(rel)
        elif re.match(r"^factories/dev/intake/[^/]+\.md$", rel) and rel not in before:
            kinds.setdefault("proposal", []).append(rel)
        else:
            pytest.fail(f"the steward wrote {rel}, which is none of its own files, a request or a proposal")
    assert set(kinds) == {"steward", "request", "proposal"}, kinds
    assert {"AUDIT.md", "steward/latest.json", "context/INDEX.md"} <= set(kinds["steward"])

    # The four duties, each found once.
    flags = out["flags"]
    stale = [f for f in flags if f["check"] == "stale-docs"]
    assert len(stale) == 1 and "factories/dev/context/env.md" in stale[0]["what"]
    cleanup = [f for f in flags if f["check"] == "cleanups"]
    assert len(cleanup) == 1 and "spike/old-idea" in cleanup[0]["what"]
    listed = cleanup[0]["what"].split(": ", 1)[1]
    assert "branch main " not in listed and f"branch {BASE} " not in listed  # protected (D3)
    report = p.json("steward/latest.json")
    assert report["counts_per_action"]["dev:merge_code_pr"] == 10
    assert len(report["auto_proposals"]) == 1
    assert [x["source"]["kind"] if isinstance(x.get("source"), dict) else x["source"]
            for x in report["proposals"]] == ["check"], report["proposals"]

    # One request per flag and one for the auto proposal; the proposal is an intake item.
    topics = []
    for rel in kinds["request"]:
        text = (p.root / rel).read_text()
        topics.append(re.search(r"^topic: (.+)$", text, re.M).group(1).strip().strip('"'))
    assert sum(t.startswith("propose auto: ") for t in topics) == 1
    assert sum(t.startswith("steward-cleanups-") for t in topics) == 1
    assert sum(t.startswith("steward-stale-docs-") for t in topics) == 1
    (proposal,) = kinds["proposal"]
    assert re.search(r"^kind: \"?proposal\"?$", (p.root / proposal).read_text(), re.M)

    # Nothing on the code host was deleted or written: only reads.
    calls = p.gh()["calls"]
    assert calls and {c[0] for c in calls} == {"GET"}, calls
    assert {"main", BASE, "spike/old-idea"} <= set(p.gh()["repos"][ADDRESS]["branches"])

    # The action is still `approval` and no change was proposed: only the owner moves it.
    assert not any(k.startswith("changes/") for k in written)


def test_the_new_code_names_no_vendor_and_passes_the_secrets_scan(skill):
    files = [SKILL / "scripts/nslib" / n for n in ("steward.py", "auto.py", "proposals.py", "audit.py", "report.py")]
    vendors = re.compile(r"github|gitlab|vercel|beads|linear|slack", re.I)
    for f in files:
        assert not vendors.search(f.read_text()), f
    out = subprocess.run([sys.executable, "-I", str(skill / "scripts" / "ns.py"), "--root", str(CORE),
                          "--role", "steward", "secrets", "scan", *map(str, files)], capture_output=True, text=True)
    assert out.returncode == 0 and '"findings": []' in out.stdout, out.stdout + out.stderr
