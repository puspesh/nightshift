"""Fixtures for the effect step tests (T5). Helpers and stand-ins: effects_support.py.

The helpers live in their own module, not here, because other test folders
have a conftest.py too, and ``from conftest import ...`` would pick the wrong one.
"""

import json

import pytest

from effects_support import MERGE, Project, effects, make_rules  # noqa: F401


@pytest.fixture
def project(ns_root):
    return Project(ns_root)


@pytest.fixture
def fake_adapter(tmp_path, monkeypatch):
    """adapters/code_host/fake/adapter.py: an outside world that remembers merges."""
    base = tmp_path / "adapters"
    folder = base / "code_host" / "fake"
    folder.mkdir(parents=True)
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"merged": {}, "searchable": True, "refuse": []}))
    folder.joinpath("adapter.py").write_text(
        "import json, pathlib\n"
        f"WORLD = pathlib.Path({str(world)!r})\n"
        "def _w(): return json.loads(WORLD.read_text())\n"
        "def effect_pre_check(effect_type, key, intent):\n"
        "    return [r for r in _w()['refuse']]\n"
        "def effect_search(operation, key, intent):\n"
        "    w = _w()\n"
        "    if not w['searchable']: return {'found': None, 'why': 'service down'}\n"
        "    sha = w['merged'].get(f\"{key['pr']}@{key['head_commit']}\")\n"
        "    return {'found': bool(sha), 'evidence': {'object_id': sha} if sha else {'note': 'not merged'}}\n"
        "def effect_check(effect_type, key, intent, done):\n"
        "    return {'result': 'verified', 'evidence': {'object_id': done['evidence'].get('object_id')}}\n"
    )
    monkeypatch.setattr(effects, "ADAPTER_DIRS", [base])

    class World:
        def merge(self, pr, head):
            w = json.loads(world.read_text())
            w["merged"][f"{pr}@{head}"] = "m" * 40
            world.write_text(json.dumps(w))
            return "m" * 40

        def set(self, **kv):
            w = json.loads(world.read_text())
            w.update(kv)
            world.write_text(json.dumps(w))

    return World()
