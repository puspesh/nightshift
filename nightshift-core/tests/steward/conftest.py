import pytest

from steward_support import make_project


@pytest.fixture
def project(ns_root, monkeypatch):
    make_project(ns_root, monkeypatch)
    return ns_root
