"""Fixtures for the task files adapter tests: a project with leads, and calls to the adapter."""

import pytest

from taskstore_support import agent, load_adapter, records, write_agents, NOW

@pytest.fixture
def project(ns_root):
    """Two factories, each with a lead on lead number 1, and a worker."""
    for f in ("development", "website"):
        (ns_root / "factories" / f).mkdir(parents=True)
    (ns_root / "nightshift.yaml").write_text("services:\n  task_store: files\n")
    write_agents(ns_root, [
        agent("dev-lead", "lead", "development", 1),
        agent("site-lead", "lead", "website", 1),
        agent("coder-1", "worker", "development"),
    ])
    return ns_root


@pytest.fixture
def tasks(project):
    """tasks("create", "--set", ..., role="dev-lead") -> result dict; errors raise as in ns.py."""
    adapter = load_adapter()

    def _call(*argv, role="dev-lead", now=NOW):
        ctx = records.make_ctx(project, role=role, now=records.parse_time(now))
        return adapter.cli(list(argv), ctx)

    _call.adapter = adapter
    return _call
