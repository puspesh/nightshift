"""T6: effective rules = type + factory.yaml, merged by each field's x-merge."""
from __future__ import annotations

import pytest

from nslib import NotFound, UsageError
from nslib import effective as eff
from t6_project import dump, good_spec, write_change, write_project


@pytest.fixture
def root(ns_root):
    return write_project(ns_root, good_spec())


def test_merge_replaces_and_merges(root):
    spec = good_spec()
    spec["factories"]["dev"]["factory"] = {
        "factory": "dev", "asks_per_day": 2,
        "envelope": {"threads_at_once": 1},                # merge: other envelope keys stay
        "agents": {"coder": {"kind": "worker", "lifetime": "transitory", "max_at_once": 1}},
        "guardrails": ["No new dependencies."],            # not in the type: added
    }
    r = write_project(root.parent / "p2", spec)
    rules, h = eff.effective(r, "dev")
    assert rules["asks_per_day"] == 2
    assert rules["envelope"] == {**good_spec()["factories"]["dev"]["type"]["envelope"], "threads_at_once": 1}
    assert rules["agents"]["coder"]["max_at_once"] == 1
    assert rules["agents"]["coder"]["tools"] == ["code"]   # agent merges key by key
    assert set(rules["agents"]) == {"lead", "coder", "reviewer"}
    assert rules["guardrails"] == ["No new dependencies."]
    assert "factory" not in rules and len(h) == 64


def test_null_removes_a_map_key():
    t = {"actions": {"a": "auto", "b": "approval"}}
    out = eff.merge_definition(t, {"factory": "x", "actions": {"a": None}})
    assert out["actions"] == {"b": "approval"}


def test_effects_hold_the_tightened_registry(root):
    rules, _ = eff.effective(root, "dev")
    assert [c["id"] for c in rules["effects"]["merge_code_pr"]["pre_check"]][-1] == "docs-same-pr"
    assert "env_var_change" in rules["effects"]
    content, _ = eff.effective(root, "content")
    assert content["effects"]["publish_post"]["release_kind"] == "post"
    assert "publish_post" not in rules["effects"]


def test_hash_is_stable_and_policy_hash_agrees(root):
    a = eff.effective(root, "dev")[1]
    assert a == eff.effective(root, "dev")[1] == eff.policy_hash(root, "dev")
    assert eff.policy_hash(root) == eff.rules_hash(eff.project(root))


def test_change_overlay_leaves_the_project_alone(root):
    cid = "orchestrator-20261230T100000Z-ab12"
    write_change(root, cid, {"factories/dev/factory.yaml": dump({"factory": "dev", "asks_per_day": 1}) + "\n"})
    assert eff.effective(root, "dev", cid)[0]["asks_per_day"] == 1
    assert eff.effective(root, "dev")[0]["asks_per_day"] == 3


def test_files_body_round_trip():
    files = {"factories/a/factory.yaml": "factory: a\n", "principles.md": "# P\n\n- P1: x\n"}
    assert eff.files_from_body("intro\n\n" + eff.files_to_body(files) + "\nafter\n") == files


@pytest.mark.parametrize("bad", ["../x", "/etc/x"])
def test_files_body_refuses_paths_outside(bad):
    with pytest.raises(UsageError):
        eff.files_from_body(f"```yaml path={bad}\na: 1\n```\n")


def test_cli(root):
    out = eff.cli(["effective", "--factory", "dev"], {"root": root})
    assert out["effective"]["asks_per_day"] == 3 and len(out["hash"]) == 64
    with pytest.raises(UsageError):
        eff.cli(["effective"], {"root": root})
    with pytest.raises(NotFound):
        eff.cli(["effective", "--factory", "nope"], {"root": root})
    with pytest.raises(NotFound):
        eff.cli(["effective", "--factory", "dev", "--change", "orchestrator-20261230T100000Z-zz99"], {"root": root})


def test_core_effects_only_where_the_factory_may_use_their_service(root):
    """A core entry applies only when the factory may use the service role it acts on (fix 11)."""
    dev = eff.effective(root, "dev")[0]["effects"]
    assert {"merge_code_pr", "env_var_change"} <= set(dev)  # code_host required, host optional
    content = eff.effective(root, "content")[0]["effects"]
    assert "merge_code_pr" not in content and "env_var_change" not in content
    assert "publish_post" in content
    assert eff.entry_role(eff.core_registry()["env_var_change"]) == "host"


def test_policy_lists_no_effect_the_factory_cannot_use(root):
    from nslib import policy
    text, _ = policy.text(root, "content")
    assert "merge_code_pr" not in text and "env_var_change" not in text
    assert "merge_code_pr" in policy.text(root, "dev")[0]
