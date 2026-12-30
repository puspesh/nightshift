import os
import re
from datetime import datetime, timedelta, timezone

import pytest

from nslib import ids

T = datetime(2026, 12, 30, 9, 58, 3, tzinfo=timezone.utc)


def test_new_id_format():
    assert ids.new_id("orchestrator", now=T, rand="k4f2") == "orchestrator-20261230T095803Z-k4f2"


def test_new_id_uses_utc():
    sgt = timezone(timedelta(hours=8))
    assert ids.new_id("worker", now=T.astimezone(sgt), rand="abcd") == "worker-20261230T095803Z-abcd"


def test_new_id_random_part():
    made = {ids.new_id("worker", now=T) for _ in range(200)}
    assert len(made) > 150  # 36^4 choices; repeats in 200 draws are rare
    for i in made:
        assert re.fullmatch(r"worker-20261230T095803Z-[a-z0-9]{4}", i)


def test_new_id_default_time_is_now():
    role, when, _ = ids.parse_id(ids.new_id("steward"))
    assert role == "steward"
    assert abs((datetime.now(timezone.utc) - when).total_seconds()) < 5


@pytest.mark.parametrize("role", ["website-lead", "coder-1", "r2", "steward"])
def test_roles_accepted(role):
    assert ids.parse_id(ids.new_id(role))[0] == role


@pytest.mark.parametrize("role", ["", "Lead", "1lead", "lead_1", "lead--x", "-lead", "lead-", "le ad", None])
def test_bad_roles_refused(role):
    with pytest.raises(ids.IdError):
        ids.new_id(role)


def test_naive_time_refused():
    with pytest.raises(ids.IdError):
        ids.new_id("worker", now=datetime(2026, 12, 30))


@pytest.mark.parametrize("rand", ["abc", "abcde", "ABCD", "ab_d"])
def test_bad_rand_refused(rand):
    with pytest.raises(ids.IdError):
        ids.new_id("worker", now=T, rand=rand)


def test_parse_round_trip():
    i = ids.new_id("website-lead", now=T, rand="0z9a")
    assert ids.parse_id(i) == ("website-lead", T, "0z9a")
    assert ids.is_id(i)


@pytest.mark.parametrize("bad", ["", "R-88", "worker-20261230T095803-abcd", "worker-20261230T095803Z-abc", "Worker-20261230T095803Z-abcd"])
def test_parse_refuses_malformed(bad):
    assert not ids.is_id(bad)
    with pytest.raises(ids.IdError):
        ids.parse_id(bad)


def test_write_new_writes(tmp_path):
    p = ids.write_new(tmp_path / "a" / "x.md", "hello\n")
    assert p.read_text() == "hello\n"
    assert [f.name for f in p.parent.iterdir()] == ["x.md"]  # no temp file left


def test_write_new_refuses_overwrite(tmp_path):
    p = tmp_path / "x.md"
    ids.write_new(p, b"first")
    with pytest.raises(FileExistsError):
        ids.write_new(p, b"second")
    assert p.read_bytes() == b"first"
    assert [f.name for f in tmp_path.iterdir()] == ["x.md"]


def test_write_new_falls_back_without_hard_links(tmp_path, monkeypatch):
    def no_link(src, dst):
        raise PermissionError("links not supported")

    monkeypatch.setattr(os, "link", no_link)
    p = ids.write_new(tmp_path / "x.md", "data")
    assert p.read_text() == "data"
    with pytest.raises(FileExistsError):
        ids.write_new(p, "other")
    assert p.read_text() == "data"
    assert [f.name for f in tmp_path.iterdir()] == ["x.md"]


def test_write_new_with_id(tmp_path):
    ident, p = ids.write_new_with_id(tmp_path / "requests", "worker", "body")
    assert p.name == f"{ident}.md"
    assert ids.parse_id(ident)[0] == "worker"


def test_write_new_with_id_retries_on_collision(tmp_path, monkeypatch):
    made = iter(["worker-20261230T095803Z-aaaa", "worker-20261230T095803Z-aaaa", "worker-20261230T095803Z-bbbb"])
    monkeypatch.setattr(ids, "new_id", lambda role: next(made))
    first, _ = ids.write_new_with_id(tmp_path, "worker", "1")
    second, _ = ids.write_new_with_id(tmp_path, "worker", "2")
    assert (first, second) == ("worker-20261230T095803Z-aaaa", "worker-20261230T095803Z-bbbb")
    assert (tmp_path / f"{first}.md").read_text() == "1"


def test_write_new_with_id_gives_up(tmp_path, monkeypatch):
    monkeypatch.setattr(ids, "new_id", lambda role: "worker-20261230T095803Z-aaaa")
    ids.write_new_with_id(tmp_path, "worker", "1")
    with pytest.raises(FileExistsError):
        ids.write_new_with_id(tmp_path, "worker", "2")


def test_id_error_is_a_usage_error():
    import nslib

    assert issubclass(ids.IdError, nslib.UsageError)
    assert ids.IdError.code == 2
