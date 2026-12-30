"""Helpers for the ns.py tests: run commands in-process, and stand in for T6's policy hash."""

import json
import sys
import types
from pathlib import Path

import pytest

from ns_helpers import NOW, POLICY, SCRIPTS  # noqa: E402

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ns  # noqa: E402
import nslib  # noqa: E402



@pytest.fixture
def effective_stub(monkeypatch):
    """A stand-in nslib.effective: policy_hash, and cli("effective") from a dict per factory."""
    configs = {}
    from nslib import effective as real_effective
    mod = types.ModuleType("nslib.effective")
    mod.__getattr__ = lambda name: getattr(real_effective, name)  # the rest stays real (PEP 562)
    mod.policy_hash = lambda root, factory=None: POLICY if factory is None else (
        nslib.hashing.digest(json.dumps(configs.get(factory, {}), sort_keys=True)))

    def cli(argv, ctx):
        factory = argv[argv.index("--factory") + 1]
        if factory not in configs:
            raise nslib.NotFound(f"no factory {factory}")
        return {"effective": configs[factory], "hash": mod.policy_hash(ctx.root, factory)}

    mod.cli = cli
    monkeypatch.setitem(sys.modules, "nslib.effective", mod)
    monkeypatch.setattr(nslib, "effective", mod, raising=False)
    return configs


@pytest.fixture
def run(ns_root, capsys, effective_stub):
    """run("--role", "orchestrator", "record", "write", ...) -> (exit code, JSON output)."""

    def _run(*args, now=NOW, stdin=None, monkeypatch=None):
        argv = ["--root", str(ns_root), "--now", now, *args]
        code = ns.main(argv)
        out = capsys.readouterr().out
        lines = out.strip().splitlines()
        assert len(lines) == 1, out
        return code, json.loads(lines[0])

    return _run


@pytest.fixture
def write_file(tmp_path):
    def _w(name, text):
        p = tmp_path / name
        p.write_text(text)
        return str(p)
    return _w
