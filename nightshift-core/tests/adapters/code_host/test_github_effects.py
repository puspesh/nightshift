"""The GitHub adapter inside the real effect steps (nslib.effects, T5).

A merge goes intent (the adapter's pre-check runs) -> ``code merge`` -> a
crash before ``done`` is logged -> ``effect recover`` finds it through the
adapter's search hook. The ``gh`` CLI is faked with recorded responses, as in
test_github.py; the project, registry and rules are the T5 test project.
"""

import sys
from pathlib import Path

import pytest

pytest.importorskip("nslib.effects")
pytest.importorskip("nslib.effective")

EFFECTS_TESTS = Path(__file__).resolve().parents[2] / "effects"
if str(EFFECTS_TESTS) not in sys.path:
    sys.path.append(str(EFFECTS_TESTS))

import nslib  # noqa: E402
from nslib import ledger, records  # noqa: E402
from effects_support import HASH_A, NIGHTSHIFT, Project  # noqa: E402
from test_github import B, H, M, PR, REPO, X, gh, mod  # noqa: E402,F401 (fixtures)

KEY = f"repo={REPO},pr=42,head_commit={H}"


@pytest.fixture
def project(ns_root):
    p = Project(ns_root)
    (p.root / "nightshift.yaml").write_text(records.dump_yaml({**NIGHTSHIFT, "services": {"code_host": "github"}}))
    return p


def intent(project):
    return project.run("dev-lead", "intent", "merge_code_pr", "--factory", "dev", "--key", KEY,
                       "--content-hash", HASH_A, "--approval", project.approval())


def test_merge_crash_then_recover(gh, mod, project):
    fake = gh({("GET", PR): [(200, "pr_open"), (200, "pr_open"), (200, "pr_merged")],
               ("PUT", f"{PR}/merge"): (200, "merge_ok")})
    i = intent(project)["intent"]
    out = mod.cli(["merge", "--repo", REPO, "--pr", "42", "--expected-head", H, "--intent", i], project.ctx("dev-lead"))
    assert out["merge_sha"] == M
    # Crash: `effect done` never ran. Recovery asks the adapter's search hook.
    rec = project.run("orchestrator", "recover", i)
    assert rec["found"] is True
    done = ledger.events(project.root, kind="done")[0]
    assert done["recovered"] is True and done["evidence"]["merge_sha"] == M
    assert [c[0] for c in fake.calls].count("PUT") == 1


def test_merge_by_another_role_is_refused(gh, mod, project):
    fake = gh({("GET", PR): (200, "pr_open")})
    i = intent(project)["intent"]
    calls = len(fake.calls)
    with pytest.raises(nslib.Refused):
        mod.cli(["merge", "--repo", REPO, "--pr", "42", "--expected-head", H, "--intent", i], project.ctx("coder-1"))
    assert len(fake.calls) == calls


def test_intent_refused_by_adapter_pre_check_when_head_moved(gh, project):
    gh({("GET", PR): (200, "pr_open_other_head")})
    with pytest.raises(nslib.Refused) as e:
        intent(project)
    assert any(r.startswith("adapter:") for r in e.value.result["reasons"])
    assert ledger.events(project.root, kind="intent") == []


def test_recover_certain_not_merged_writes_not_done(gh, project):
    gh({("GET", PR): [(200, "pr_open"), (200, "pr_closed")]})
    i = intent(project)["intent"]
    assert project.run("dev-lead", "recover", i)["found"] is False
    assert ledger.events(project.root, kind="not-done")
