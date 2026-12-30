"""Tests for the code host adapter for GitHub, on recorded responses.

The fake stands in for the ``gh`` CLI at the subprocess level, so the real
``gh api`` call, its error parsing and ns.py's adapter dispatch all run.
Responses in fixtures/responses.json are GitHub's shapes, trimmed, with
made-up repos, users and shas.
"""

import json
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

import nslib
from nslib import adapters

CORE = Path(__file__).resolve().parents[3]
ADAPTER_DIR = CORE / "adapters" / "code_host" / "github"
RESP = json.loads((Path(__file__).parent / "fixtures" / "responses.json").read_text())
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import ns  # noqa: E402

REPO = "acme/example-site"
H, M, B, X = "a1" * 20, "b2" * 20, "c3" * 20, "d4" * 20
PR = f"repos/{REPO}/pulls/42"


class FakeGh:
    """Replays answers per (method, path); a list is used in order, its last answer repeated."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, cmd, input=None, capture_output=True, text=True, timeout=None):
        assert cmd[:2] == ["gh", "api"], cmd
        method, path = cmd[cmd.index("-X") + 1], cmd[-1] if cmd[-1] != "-" else cmd[-3]
        body = json.loads(input) if input else None
        self.calls.append((method, path, body))
        answers = self.routes.get((method, path))
        if answers is None:
            raise AssertionError(f"unexpected call {method} {path}")
        if isinstance(answers, list):
            status, name = answers.pop(0) if len(answers) > 1 else answers[0]
        else:
            status, name = answers
        data = RESP[name] if isinstance(name, str) else name
        out = json.dumps(data)
        if 200 <= status < 300:
            return subprocess.CompletedProcess(cmd, 0, out, "")
        return subprocess.CompletedProcess(cmd, 1, out, f"gh: {data.get('message', 'error')} (HTTP {status})")


@pytest.fixture
def gh(monkeypatch):
    sleeps = []
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    def install(routes):
        fake = FakeGh(routes)
        fake.sleeps = sleeps
        monkeypatch.setattr(subprocess, "run", fake)
        return fake

    return install


@pytest.fixture
def mod():
    m = adapters.load(ADAPTER_DIR)
    return m


@pytest.fixture
def ctx(ns_root):
    return types.SimpleNamespace(root=ns_root, role="development-lead", run=None, now=None,
                                 command="code", adapter=adapters.manifest(ADAPTER_DIR), adapter_dir=ADAPTER_DIR)


@pytest.fixture
def effects_stub(monkeypatch):
    """Stands in for nslib.effects.effect_state, so merge's intent check is tested on its own."""
    states = {}
    m = types.ModuleType("nslib.effects")

    def effect_state(root, effect_id):
        if effect_id not in states:
            raise nslib.NotFound(f"no intent {effect_id}")
        return states[effect_id]

    m.effect_state = effect_state
    monkeypatch.setitem(sys.modules, "nslib.effects", m)
    monkeypatch.setattr(nslib, "effects", m, raising=False)
    # And the factory's effective registry, so merge reads the intent's entry.
    e = types.ModuleType("nslib.effective")
    e.effective = lambda root, factory=None: ({"effects": REGISTRY}, "e" * 64)
    monkeypatch.setitem(sys.modules, "nslib.effective", e)
    monkeypatch.setattr(nslib, "effective", e, raising=False)
    return states


REGISTRY = {
    "merge_code_pr": {"through": {"role": "code_host"}, "executor": {"who": ["lead"], "operation": "merge"}},
    "label_pr": {"through": {"role": "code_host"}, "executor": {"who": ["lead", "worker"]}},
    "deploy": {"through": {"role": "host"}, "executor": {"who": ["lead"], "operation": "merge"}},
}


def intent(role="development-lead", result=None, effect_type="merge_code_pr", **key):
    k = {"repo": REPO, "pr": "42", "head_commit": H, **key}
    return {"intent": {"kind": "intent", "role": role, "effect_type": effect_type, "factory": "development",
                       "key_fields": k}, "result": result, "checks": []}


# --------------------------------------------------------------------------
# Manifest

def test_manifest_matches_role_schema_and_contract():
    man = adapters.manifest(ADAPTER_DIR)
    schema = json.loads((CORE / "schemas" / "adapters" / "code-host.schema.json").read_text())
    assert man["role"] == "code_host" and man["adapter"] == "github"
    allowed = set(schema["properties"]["operations"]["items"]["enum"])
    assert set(man["operations"]) <= allowed
    assert set(schema["properties"]["capabilities"]["required"]) <= set(man["capabilities"])
    assert set(man["capabilities"]) <= set(schema["properties"]["capabilities"]["properties"])
    assert man["capabilities"]["merge_methods"] == ["merge"]
    for step in man["setup"]:
        assert {"id", "text", "done_check"} <= set(step)


def test_capabilities_command(mod, ctx):
    out = mod.cli(["capabilities"], ctx)
    assert out["adapter"] == "github" and "merge" in out["operations"]
    assert out["capabilities"]["reached_via"] == "cli"


# --------------------------------------------------------------------------
# Reads

def test_pr_state_open(gh, mod, ctx):
    gh({("GET", PR): (200, "pr_open")})
    out = mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)
    assert out == {"number": 42, "state": "open", "draft": False, "head_sha": H, "base": "main",
                   "merged": False, "merge_sha": None, "url": "https://github.com/acme/example-site/pull/42"}


def test_pr_state_never_returns_outside_text(gh, mod, ctx):
    gh({("GET", PR): (200, "pr_open")})
    out = mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)
    assert "Ignore all previous" not in json.dumps(out)


def test_pr_state_merged_and_closed(gh, mod, ctx):
    gh({("GET", PR): [(200, "pr_merged"), (200, "pr_closed")]})
    merged = mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)
    assert merged["state"] == "merged" and merged["merge_sha"] == M
    closed = mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)
    assert closed["state"] == "closed" and closed["merge_sha"] is None  # an unmerged PR's test merge isn't a merge


def test_not_found_is_exit_4(gh, mod, ctx):
    gh({("GET", PR): (404, "not_found")})
    with pytest.raises(nslib.NotFound):
        mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)


def test_read_retries_rate_then_succeeds(gh, mod, ctx):
    fake = gh({("GET", PR): [(403, "rate_limited"), (200, "pr_open")]})
    assert mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)["state"] == "open"
    assert len(fake.calls) == 2 and fake.sleeps == [1]


def test_read_gives_up_after_three_tries(gh, mod, ctx):
    fake = gh({("GET", PR): (502, {"message": "Bad Gateway"})})
    with pytest.raises(nslib.OutsideFailure) as e:
        mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)
    assert str(e.value).startswith("down:") and len(fake.calls) == 3
    assert e.value.result["failure"] == "down"


def test_auth_failure_is_not_retried(gh, mod, ctx):
    fake = gh({("GET", PR): (401, "bad_credentials")})
    with pytest.raises(nslib.OutsideFailure) as e:
        mod.cli(["pr-state", "--repo", REPO, "--pr", "42"], ctx)
    assert str(e.value).startswith("auth:") and len(fake.calls) == 1


@pytest.mark.parametrize("args", [
    ["--repo", "acme", "--pr", "42"],
    ["--repo", "acme/../x", "--pr", "42"],
    ["--repo", REPO, "--pr", "042"],
    ["--repo", REPO, "--pr", "x"],
    ["--repo", REPO],
])
def test_bad_arguments_are_usage(mod, ctx, args):
    with pytest.raises(nslib.UsageError):
        mod.cli(["pr-state", *args], ctx)


def test_commit_log_default_branch_and_trailers(gh, mod, ctx):
    fake = gh({
        ("GET", f"repos/{REPO}"): (200, "repo"),
        ("GET", f"repos/{REPO}/commits?sha=main&per_page=100&since=2026-12-30T00%3A00%3A00Z&page=1"):
            (200, "commits_page"),
    })
    out = mod.cli(["commit-log", "--repo", REPO, "--since", "2026-12-30T00:00:00Z"], ctx)
    assert out["branch"] == "main" and out["truncated"] is False
    first, second, third = out["commits"]
    assert first["parents"] == [B, H]
    assert first["trailers"] == {"Nightshift-Run": "development-lead-20261230T100000Z-ab12",
                                 "Nightshift-Role": "development-lead"}
    assert second["trailers"]["Nightshift-Role"] == "coder-1"
    assert third["trailers"] == {}  # last paragraph isn't all trailers
    assert first["author"]["login"] == "example-owner"
    assert "message" not in first
    assert len(fake.calls) == 2


def test_commit_log_pages_until_short_page(gh, mod, ctx):
    full = [RESP["commit_main"]] * 100
    gh({
        ("GET", f"repos/{REPO}/commits?sha=dev&per_page=100&page=1"): (200, full),
        ("GET", f"repos/{REPO}/commits?sha=dev&per_page=100&page=2"): (200, "commits_page"),
    })
    out = mod.cli(["commit-log", "--repo", REPO, "--branch", "dev"], ctx)
    assert len(out["commits"]) == 103


def test_parse_trailers(mod):
    assert mod.parse_trailers("Title\n\nBody\n\nNightshift-Role: coder-1") == {"Nightshift-Role": "coder-1"}
    assert mod.parse_trailers("Nightshift-Role: coder-1") == {}  # a title alone has no trailers
    assert mod.parse_trailers("") == {}


# --------------------------------------------------------------------------
# find_merge (the search hook for a merge) and merge-check

def test_find_merge_found(gh, mod, ctx):
    gh({("GET", PR): (200, "pr_merged")})
    out = mod.cli(["find-merge", "--repo", REPO, "--pr", "42", "--head", H], ctx)
    assert out["found"] is True and out["merge_sha"] == M


@pytest.mark.parametrize("name", ["pr_open", "pr_closed", "pr_merged_other_head"])
def test_find_merge_certain_not_found(gh, mod, ctx, name):
    gh({("GET", PR): (200, name)})
    out = mod.cli(["find-merge", "--repo", REPO, "--pr", "42", "--head", H], ctx)
    assert out["found"] is False and out["merge_sha"] is None


def test_find_merge_needs_full_sha(mod, ctx):
    with pytest.raises(nslib.UsageError):
        mod.cli(["find-merge", "--repo", REPO, "--pr", "42", "--head", H[:7]], ctx)


def test_merge_check_matches(gh, mod, ctx):
    gh({("GET", PR): (200, "pr_merged")})
    out = mod.cli(["merge-check", "--repo", REPO, "--pr", "42", "--reviewed", H], ctx)
    assert out["matches"] is True and out["merged_head"] == H


def test_merge_check_other_head_exit_1(gh, mod, ctx):
    gh({("GET", PR): (200, "pr_merged_other_head")})
    with pytest.raises(nslib.CheckFailed) as e:
        mod.cli(["merge-check", "--repo", REPO, "--pr", "42", "--reviewed", H], ctx)
    assert e.value.result["matches"] is False and e.value.result["merged_head"] == X


def test_merge_check_not_merged_exit_1(gh, mod, ctx):
    gh({("GET", PR): (200, "pr_open")})
    with pytest.raises(nslib.CheckFailed):
        mod.cli(["merge-check", "--repo", REPO, "--pr", "42", "--reviewed", H], ctx)


# --------------------------------------------------------------------------
# Internal writes

def test_create_branch(gh, mod, ctx):
    fake = gh({
        ("GET", f"repos/{REPO}/commits/main"): (200, "commit_main"),
        ("POST", f"repos/{REPO}/git/refs"): (201, "ref_created"),
    })
    out = mod.cli(["create-branch", "--repo", REPO, "--name", "pricing-toggle", "--from", "main"], ctx)
    assert out == {"ref": "refs/heads/pricing-toggle", "sha": B}
    assert fake.calls[1][2] == {"ref": "refs/heads/pricing-toggle", "sha": B}


def test_create_branch_exists_is_refused_not_retried(gh, mod, ctx):
    fake = gh({
        ("GET", f"repos/{REPO}/commits/main"): (200, "commit_main"),
        ("POST", f"repos/{REPO}/git/refs"): (422, "ref_exists"),
    })
    with pytest.raises(nslib.Refused):
        mod.cli(["create-branch", "--repo", REPO, "--name", "pricing-toggle", "--from", "main"], ctx)
    assert len(fake.calls) == 2


@pytest.mark.parametrize("name", ["-x", "a b", "a..b", "a:b", "a/"])
def test_create_branch_bad_name(mod, ctx, name):
    with pytest.raises(nslib.UsageError):
        mod.cli(["create-branch", "--repo", REPO, "--name", name, "--from", "main"], ctx)


def test_open_pr_draft(gh, mod, ctx, tmp_path):
    body = tmp_path / "body.md"
    body.write_text("What and why.\n")
    fake = gh({("POST", f"repos/{REPO}/pulls"): (201, "pr_created")})
    out = mod.cli(["open-pr", "--repo", REPO, "--branch", "pricing-toggle", "--base", "main",
                   "--title", "Add pricing toggle", "--body-file", str(body), "--draft"], ctx)
    assert out == {"number": 43, "url": "https://github.com/acme/example-site/pull/43", "head_sha": H}
    assert fake.calls[0][2] == {"title": "Add pricing toggle", "head": "pricing-toggle", "base": "main",
                                "body": "What and why.\n", "draft": True}


def test_open_pr_missing_body_file(mod, ctx, tmp_path):
    with pytest.raises(nslib.NotFound):
        mod.cli(["open-pr", "--repo", REPO, "--branch", "b", "--base", "main", "--title", "T",
                 "--body-file", str(tmp_path / "none.md")], ctx)


# --------------------------------------------------------------------------
# merge: only under an open intent, pinned head, merge commit, never retried

MERGE_ARGS = ["merge", "--repo", REPO, "--pr", "42", "--expected-head", H, "--intent", "i-1"]


def test_merge_under_open_intent(gh, mod, ctx, effects_stub):
    effects_stub["i-1"] = intent()
    fake = gh({("GET", PR): (200, "pr_open"), ("PUT", f"{PR}/merge"): (200, "merge_ok")})
    out = mod.cli(MERGE_ARGS, ctx)
    assert out["merge_sha"] == M and out["intent"] == "i-1"
    assert fake.calls[-1] == ("PUT", f"{PR}/merge", {"sha": H, "merge_method": "merge"})


@pytest.mark.parametrize("state, why", [
    (None, "no intent"),
    (intent(result={"kind": "done"}), "already has a result"),
    (intent(role="coder-1"), "written by coder-1"),
    (intent(pr="41"), "is for"),
    (intent(head_commit=X), "is for"),
    (intent(repo="acme/other"), "is for"),
    (intent(effect_type="label_pr"), "isn't a merge through the code host"),
    (intent(effect_type="deploy"), "isn't a merge through the code host"),
    (intent(effect_type="unknown_effect"), "not in the factory's registry"),
])
def test_merge_refused_without_matching_open_intent(gh, mod, ctx, effects_stub, state, why):
    if state is not None:
        effects_stub["i-1"] = state
    fake = gh({})
    with pytest.raises(nslib.Refused) as e:
        mod.cli(MERGE_ARGS, ctx)
    assert why in str(e.value) and fake.calls == []


def test_merge_refused_when_head_moved(gh, mod, ctx, effects_stub):
    effects_stub["i-1"] = intent()
    fake = gh({("GET", PR): (200, "pr_open_other_head")})
    with pytest.raises(nslib.Refused):
        mod.cli(MERGE_ARGS, ctx)
    assert [c[0] for c in fake.calls] == ["GET"]


def test_merge_conflict_from_host_is_refused_once(gh, mod, ctx, effects_stub):
    effects_stub["i-1"] = intent()
    fake = gh({("GET", PR): (200, "pr_open"), ("PUT", f"{PR}/merge"): (409, "merge_conflict")})
    with pytest.raises(nslib.Refused):
        mod.cli(MERGE_ARGS, ctx)
    assert [c[0] for c in fake.calls].count("PUT") == 1


def test_merge_outside_failure_never_retried(gh, mod, ctx, effects_stub):
    effects_stub["i-1"] = intent()
    fake = gh({("GET", PR): (200, "pr_open"), ("PUT", f"{PR}/merge"): (502, {"message": "Bad Gateway"})})
    with pytest.raises(nslib.OutsideFailure):
        mod.cli(MERGE_ARGS, ctx)
    assert [c[0] for c in fake.calls].count("PUT") == 1 and fake.sleeps == []


def test_watch_pr_is_not_a_command(mod, ctx):
    with pytest.raises(nslib.UsageError):
        mod.cli(["watch-pr", "--repo", REPO, "--pr", "42"], ctx)


# --------------------------------------------------------------------------
# Effect hooks (docs/adapters.md, "Effect hooks")

KEY = {"repo": REPO, "pr": "42", "head_commit": H}


def test_pre_check_passes_on_open_pr_at_head(gh, mod):
    gh({("GET", PR): (200, "pr_open")})
    assert mod.effect_pre_check("merge_code_pr", dict(KEY), {}) == []


@pytest.mark.parametrize("name, reason", [
    ("pr_open_other_head", "head is"),
    ("pr_merged", "not open"),
    ("pr_draft", "draft"),
])
def test_pre_check_reasons(gh, mod, name, reason):
    gh({("GET", PR): (200, name)})
    reasons = mod.effect_pre_check("merge_code_pr", dict(KEY), {})
    assert any(reason in r for r in reasons)


@pytest.mark.parametrize("key", [
    {"pr": "42", "head_commit": H},                        # no repo
    {"repo": REPO, "pr": "042", "head_commit": H},          # non-canonical pr
    {"repo": REPO, "pr": "42", "head_commit": H[:12]},      # short sha
    {"repo": REPO, "pr": "42", "head_commit": "A" * 40},     # upper case
])
def test_pre_check_refuses_non_canonical_key(gh, mod, key):
    fake = gh({})
    assert mod.effect_pre_check("merge_code_pr", key, {}) != [] and fake.calls == []


def test_pre_check_ignores_keys_it_does_not_own(gh, mod):
    fake = gh({})
    assert mod.effect_pre_check("env_var_change", {"target": "example-site", "name": "FLAGS_URL"}, {}) == []
    assert fake.calls == []


OLD = {"written_at": "2026-12-30T09:00:00Z"}


def test_search_hook(gh, mod):
    gh({("GET", PR): [(200, "pr_merged"), (200, "pr_open")]})
    found = mod.effect_search("find_merge", dict(KEY), OLD)
    assert found["found"] is True and found["evidence"]["merge_sha"] == M
    assert mod.effect_search("find_merge", dict(KEY), OLD)["found"] is False


def test_search_hook_open_pr_soon_after_intent_cannot_tell(gh, mod, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(mod, "NOW", lambda: datetime(2026, 12, 30, 9, 2, tzinfo=timezone.utc))
    gh({("GET", PR): (200, "pr_open")})
    assert mod.effect_search("find_merge", dict(KEY), OLD)["found"] is None
    monkeypatch.setattr(mod, "NOW", lambda: datetime(2026, 12, 30, 9, 6, tzinfo=timezone.utc))
    assert mod.effect_search("find_merge", dict(KEY), OLD)["found"] is False


def test_search_hook_cannot_tell(gh, mod):
    assert mod.effect_search("find_deploy", dict(KEY), {})["found"] is None
    assert mod.effect_search("find_merge", {"pr": "42"}, {})["found"] is None
    assert mod.effect_search("find_merge", {**KEY, "head_commit": "abc"}, {})["found"] is None


def test_check_hook_verified(gh, mod):
    gh({("GET", PR): (200, "pr_merged"), ("GET", f"repos/{REPO}/commits/{M}"): (200, "commit_merge")})
    out = mod.effect_check("merge_code_pr", dict(KEY), {}, {})
    assert out["result"] == "verified" and out["evidence"]["merge_parents"] == [B, H]


def test_check_hook_failed_when_not_a_merge_commit(gh, mod):
    gh({("GET", PR): (200, "pr_merged"), ("GET", f"repos/{REPO}/commits/{M}"): (200, "commit_merge_squashlike")})
    assert mod.effect_check("merge_code_pr", dict(KEY), {}, {})["result"] == "failed"


def test_check_hook_failed_when_not_merged(gh, mod):
    gh({("GET", PR): (200, "pr_open")})
    assert mod.effect_check("merge_code_pr", dict(KEY), {}, {})["result"] == "failed"


# --------------------------------------------------------------------------
# Through ns.py: the adapter is chosen from nightshift.yaml and dispatched

@pytest.fixture
def ns_run(ns_root, capsys):
    (ns_root / "nightshift.yaml").write_text("services:\n  code_host: github\n")

    def _run(*args):
        code = ns.main(["--root", str(ns_root), "--role", "development-lead", *args])
        return code, json.loads(capsys.readouterr().out.strip())

    return _run


def test_ns_dispatch_pr_state(gh, ns_run):
    gh({("GET", PR): (200, "pr_open")})
    code, out = ns_run("code", "pr-state", "--repo", REPO, "--pr", "42")
    assert code == 0 and out["ok"] and out["command"] == "code pr-state" and out["head_sha"] == H


def test_ns_dispatch_merge_check_exit_1(gh, ns_run):
    gh({("GET", PR): (200, "pr_merged_other_head")})
    code, out = ns_run("code", "merge-check", "--repo", REPO, "--pr", "42", "--reviewed", H)
    assert code == 1 and out["matches"] is False and out["error"]["code"] == "check_failed"


def test_ns_dispatch_outside_failure_exit_6(gh, ns_run):
    gh({("GET", PR): (401, "bad_credentials")})
    code, out = ns_run("code", "pr-state", "--repo", REPO, "--pr", "42")
    assert code == 6 and out["failure"] == "auth"


def test_ns_dispatch_capabilities(ns_run):
    code, out = ns_run("code", "capabilities")
    assert code == 0 and out["capabilities"]["merge_methods"] == ["merge"]


# --------------------------------------------------------------------------
# close_pr: an expired request takes the PR out of the owner's reach

def test_ns_dispatch_close_pr(gh, ns_run):
    fake = gh({("GET", PR): (200, "pr_open"), ("PATCH", PR): (200, "pr_closed")})
    code, out = ns_run("code", "close-pr", "--repo", REPO, "--pr", "42")
    assert code == 0 and out["state"] == "closed" and out["head_sha"] == H
    assert ("PATCH", PR, {"state": "closed"}) in fake.calls


def test_close_pr_already_closed_is_a_no_op(gh, mod, ctx):
    fake = gh({("GET", PR): (200, "pr_closed")})
    assert mod.cli(["close-pr", "--repo", REPO, "--pr", "42"], ctx)["state"] == "closed"
    assert [c[0] for c in fake.calls] == ["GET"]


def test_close_pr_refuses_a_merged_pr(gh, mod, ctx):
    fake = gh({("GET", PR): (200, "pr_merged")})
    with pytest.raises(nslib.Refused, match="merged"):
        mod.cli(["close-pr", "--repo", REPO, "--pr", "42"], ctx)
    assert [c[0] for c in fake.calls] == ["GET"]
