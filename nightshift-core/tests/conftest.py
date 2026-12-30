"""Shared pytest setup for nightshift-core.

Run from nightshift-core/:  python3 -m pytest -q

Puts the skill's scripts folder on sys.path so tests import ``nslib``
exactly as ns.py does, and gives each test an empty project-files root.
"""

import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


@pytest.fixture
def ns_root(tmp_path):
    """An empty ``nightshift/`` folder, standing in for the one in project files."""
    root = tmp_path / "nightshift"
    root.mkdir()
    return root
