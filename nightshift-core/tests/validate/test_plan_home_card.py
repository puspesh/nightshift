"""The validator's plan-home rule for plans approved on a card (card-plans, acceptance check 4).

A card plan lives in project files, under factories/{factory}/plans/, where plan freeze makes
its frozen v<N>/ copies. The good project's content factory is such a factory.
"""
from __future__ import annotations

import pytest

from nslib import validate as v
from t6_project import good_spec, write_project


def plan_home_findings(root):
    return [f for f in v.validate(root)["findings"] if f["rule"] == "plan-home"]


def with_home(ns_root, **home):
    spec = good_spec()
    spec["factories"]["content"]["type"]["plan_home"].update(home)
    return write_project(ns_root, spec)


def test_card_plan_home_in_the_factory_plans_folder_passes(ns_root):
    assert plan_home_findings(with_home(ns_root)) == []


def test_card_plan_home_with_its_versions_below_passes(ns_root):
    assert plan_home_findings(with_home(ns_root, path="factories/{factory}/plans/{slug}/v{version}/")) == []


def test_card_plan_home_outside_project_files_is_refused(ns_root):
    out = plan_home_findings(with_home(ns_root, where="repo"))
    assert len(out) == 1 and "needs where: project_files" in out[0]["message"]
    assert out[0]["path"] == "factories/content/type/type.yaml"


@pytest.mark.parametrize("path", [
    "plans/{slug}/v{version}/",                       # the old example: not under the factory
    "factories/other/plans/{slug}/",                  # another factory's folder, by name
    "factories/{factory}/drafts/{slug}/",             # the factory's folder, not its plans
    "factories/{factory}/plans/../../x/{slug}/",      # climbs out
    "shared/{slug}/",
])
def test_card_plan_home_outside_the_factory_plans_folder_is_refused(ns_root, path):
    out = plan_home_findings(with_home(ns_root, path=path))
    assert len(out) == 1 and "needs a path under factories/{factory}/plans/" in out[0]["message"]


def test_both_card_problems_are_reported(ns_root):
    out = plan_home_findings(with_home(ns_root, where="repo", path="docs/plans/{slug}/"))
    assert len(out) == 2


def test_card_case_doesnt_ask_for_the_merge_rules(ns_root):
    """No repo, no tool that merges: a card plan needs neither."""
    spec = good_spec()
    content = spec["factories"]["content"]["type"]
    assert not content.get("tools") or all(t.get("role") != "code_host" for t in content["tools"].values())
    assert plan_home_findings(write_project(ns_root, spec)) == []
