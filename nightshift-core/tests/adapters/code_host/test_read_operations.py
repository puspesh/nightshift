"""steward-full T9: the code host adapter's four read-only operations, on a fake HTTP layer.

``list_branches``, ``list_drafts``, ``search_code`` and ``commits_by_path`` (docs/adapters.md,
code_host) only GET. The fake stands in for the adapter's transport, so nothing reaches the
network; one test goes through ns.py with ``gh`` faked at the subprocess level. Repos, users,
paths and shas are made up.
"""

import base64
import json
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from nslib import NotFound, OutsideFailure, UsageError, adapters

CORE = Path(__file__).resolve().parents[3]
ADAPTER_DIR = CORE / "adapters" / "code_host" / "github"
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import ns  # noqa: E402

REPO = "acme/example-site"
A, B, C, D = "a1" * 20, "b2" * 20, "c3" * 20, "d4" * 20
READ_OPS = ["list_branches", "list_drafts", "search_code", "commits_by_path"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a test tried to reach the network")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


def R(path, params=None):
    """A route key: the path and the query parameters it must carry."""
    return path, frozenset((params or {}).items())


class FakeHttp:
    """Answers GETs by path (query string matched by its parameters); records every call."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        base, _, query = path.partition("?")
        params = {k: v[0] for k, v in parse_qs(query).items()}
        for (route, want), answer in self.routes.items():
            if route == base and all(params.get(k) == v for k, v in want):
                return answer(params) if callable(answer) else answer
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture
def mod(monkeypatch):
    m = adapters.load(ADAPTER_DIR)
    monkeypatch.setattr(m, "SLEEP", lambda s: None)
    return m


def install(mod, routes):
    fake = FakeHttp(routes)
    mod.TRANSPORT = fake
    return fake


def commit(sha, when):
    return {"sha": sha, "commit": {"committer": {"date": when}, "author": {"date": when}}}


def only_gets(fake):
    assert fake.calls and all(m == "GET" and b is None for m, _, b in fake.calls)


# --------------------------------------------------------------------------
# Manifest


def test_the_manifest_lists_the_four_and_still_validates():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    man = adapters.manifest(ADAPTER_DIR)
    assert all(op in man["operations"] for op in READ_OPS)
    docs = [json.loads(p.read_text()) for p in (CORE / "schemas").rglob("*.json")]
    reg = referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])
    schema = json.loads((CORE / "schemas" / "adapters" / "code-host.schema.json").read_text())
    jsonschema.Draft202012Validator(schema, registry=reg).validate(man)


# --------------------------------------------------------------------------
# list_branches


def test_list_branches_gives_each_name_and_last_commit_time(mod):
    fake = install(mod, {
        R(f"repos/{REPO}/branches", {"page": "1"}): (200, [{"name": "main", "commit": {"sha": A}},
                                                         {"name": "task/old", "commit": {"sha": B}}]),
        R(f"repos/{REPO}/commits/{A}"): (200, commit(A, "2026-12-30T09:00:00Z")),
        R(f"repos/{REPO}/commits/{B}"): (200, commit(B, "2026-11-02T09:00:00Z")),
    })
    out = mod.list_branches(REPO)
    assert out["branches"] == [{"name": "main", "sha": A, "last_commit_at": "2026-12-30T09:00:00Z"},
                               {"name": "task/old", "sha": B, "last_commit_at": "2026-11-02T09:00:00Z"}]
    assert out["truncated"] is False
    only_gets(fake)


def test_list_branches_pages_and_caps(mod, monkeypatch):
    monkeypatch.setattr(mod, "PER_PAGE", 2)
    monkeypatch.setattr(mod, "MAX_BRANCHES", 3)
    page = lambda n: [{"name": f"b{n}-{i}", "commit": {"sha": A}} for i in range(2)]  # noqa: E731
    fake = install(mod, {
        R(f"repos/{REPO}/branches", {"page": "1"}): (200, page(1)),
        R(f"repos/{REPO}/branches", {"page": "2"}): (200, page(2)),
        R(f"repos/{REPO}/branches", {"page": "3"}): (200, []),
        R(f"repos/{REPO}/commits/{A}"): (200, commit(A, "2026-12-01T00:00:00Z")),
    })
    out = mod.list_branches(REPO)
    assert [b["name"] for b in out["branches"]] == ["b1-0", "b1-1", "b2-0"] and out["truncated"] is True
    assert sum(1 for _, p, _ in fake.calls if "/commits/" in p) == 3


# --------------------------------------------------------------------------
# list_drafts


def test_list_drafts_keeps_only_open_drafts(mod):
    fake = install(mod, {
        R(f"repos/{REPO}/pulls", {"state": "open", "page": "1"}): (200, [
            {"number": 7, "draft": True, "head": {"ref": "task/wip"}, "updated_at": "2026-12-01T10:00:00Z",
             "title": "ignored text", "body": "ignored text"},
            {"number": 8, "draft": False, "head": {"ref": "task/ready"}, "updated_at": "2026-12-29T10:00:00Z"},
        ]),
    })
    out = mod.list_drafts(REPO)
    assert out["drafts"] == [{"number": 7, "branch": "task/wip", "updated_at": "2026-12-01T10:00:00Z"}]
    assert "ignored text" not in json.dumps(out)  # no PR text comes back
    only_gets(fake)


# --------------------------------------------------------------------------
# search_code


def content(text):
    return (200, {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()})


def test_search_code_returns_path_line_and_text(mod):
    fake = install(mod, {
        R("search/code", {"page": "1"}): (200, {"items": [{"path": "src/report.py"}, {"path": "docs/notes.md"},
                                                          {"path": "src/report.py"}]}),
        R(f"repos/{REPO}/contents/src/report.py"): content("import x\n\n# TODO: handle empty rows\nrows = []\n"),
        R(f"repos/{REPO}/contents/docs/notes.md"): content("- todo: write the guide\n"),
    })
    out = mod.search_code(REPO, "TODO")
    assert out["matches"] == [{"path": "docs/notes.md", "line": 1, "text": "- todo: write the guide"},
                              {"path": "src/report.py", "line": 3, "text": "# TODO: handle empty rows"}]
    q = parse_qs(urlsplit(fake.calls[0][1]).query)["q"][0]
    assert q == f'"TODO" repo:{REPO}'
    assert sum(1 for _, p, _ in fake.calls if "/contents/" in p) == 2  # each file read once
    only_gets(fake)


def test_search_code_skips_binary_files_and_caps_files(mod, monkeypatch):
    monkeypatch.setattr(mod, "MAX_SEARCH_FILES", 1)
    install(mod, {
        R("search/code", {"page": "1"}): (200, {"items": [{"path": "a.bin"}, {"path": "b.py"}]}),
        R(f"repos/{REPO}/contents/a.bin"): (200, {"encoding": "base64",
                                                        "content": base64.b64encode(b"\xff\xfeTODO").decode()}),
    })
    out = mod.search_code(REPO, "TODO")
    assert out["matches"] == [] and out["truncated"] is True


@pytest.mark.parametrize("query", ["", "   ", 'say "hi"', "two\nlines", "x" * 101])
def test_search_code_refuses_a_bad_query_before_any_call(mod, query):
    fake = install(mod, {})
    with pytest.raises(UsageError):
        mod.search_code(REPO, query)
    assert fake.calls == []


# --------------------------------------------------------------------------
# commits_by_path


def test_commits_by_path_since_a_time_unions_paths(mod):
    since = "2026-12-29T00:00:00Z"
    fake = install(mod, {
        R(f"repos/{REPO}/commits", {"path": "docs/env.md", "since": since, "page": "1"}): (200, [
            commit(B, "2026-12-30T08:00:00Z"), commit(A, "2026-12-29T10:00:00Z")]),
        R(f"repos/{REPO}/commits", {"path": "deploy.yaml", "since": since, "page": "1"}): (200, [
            commit(B, "2026-12-30T08:00:00Z")]),
    })
    out = mod.commits_by_path(REPO, ["docs/env.md", "deploy.yaml"], since)
    assert out["commits"] == [{"sha": A, "time": "2026-12-29T10:00:00Z", "paths": ["docs/env.md"]},
                              {"sha": B, "time": "2026-12-30T08:00:00Z", "paths": ["docs/env.md", "deploy.yaml"]}]
    only_gets(fake)


def test_commits_by_path_since_a_commit_reads_its_time_and_leaves_it_out(mod):
    at = "2026-12-29T07:00:00Z"
    fake = install(mod, {
        R(f"repos/{REPO}/commits/3f9c2e1"): (200, commit(C, at)),
        R(f"repos/{REPO}/commits", {"path": "docs/env.md", "since": at, "page": "1"}): (200, [
            commit(D, "2026-12-30T08:00:00Z"), commit(C, at)]),
    })
    out = mod.commits_by_path(REPO, "docs/env.md", "3f9c2e1")
    assert [c["sha"] for c in out["commits"]] == [D] and out["after"] == at
    only_gets(fake)


@pytest.mark.parametrize("paths,since", [([], "2026-12-29T00:00:00Z"), (["/etc/x"], "2026-12-29T00:00:00Z"),
                                         (["../x"], "2026-12-29T00:00:00Z"), (["docs/env.md"], "")])
def test_commits_by_path_refuses_bad_input(mod, paths, since):
    fake = install(mod, {})
    with pytest.raises(UsageError):
        mod.commits_by_path(REPO, paths, since)
    assert fake.calls == []


# --------------------------------------------------------------------------
# Failures map to the adapter's kinds; reads retry, still only GETs


def test_failures_map_to_kinds_and_not_found(mod):
    install(mod, {R(f"repos/{REPO}/pulls"): (401, {"message": "Bad credentials"})})
    with pytest.raises(OutsideFailure, match="^auth:"):
        mod.list_drafts(REPO)
    install(mod, {R(f"repos/{REPO}/pulls"): (403, {"message": "API rate limit exceeded"})})
    with pytest.raises(OutsideFailure, match="^rate:"):
        mod.list_drafts(REPO)
    fake = install(mod, {R(f"repos/{REPO}/branches"): (502, None)})
    with pytest.raises(OutsideFailure, match="^down:"):
        mod.list_branches(REPO)
    assert len(fake.calls) == mod.READ_TRIES
    install(mod, {R(f"repos/{REPO}/commits/3f9c2e1"): (404, {"message": "Not Found"})})
    with pytest.raises(NotFound):
        mod.commits_by_path(REPO, ["docs/env.md"], "3f9c2e1")


def test_no_operation_here_writes(mod):
    """Every call the four make is a GET with no body, whatever they read."""
    fake = install(mod, {
        R(f"repos/{REPO}/branches"): (200, [{"name": "main", "commit": {"sha": A}}]),
        R(f"repos/{REPO}/commits/{A}"): (200, commit(A, "2026-12-30T09:00:00Z")),
        R(f"repos/{REPO}/pulls"): (200, []),
        R("search/code"): (200, {"items": []}),
        R(f"repos/{REPO}/commits"): (200, []),
    })
    mod.list_branches(REPO)
    mod.list_drafts(REPO)
    mod.search_code(REPO, "FIXME")
    mod.commits_by_path(REPO, ["docs/env.md"], "2026-12-29T00:00:00Z")
    only_gets(fake)


# --------------------------------------------------------------------------
# Through ns.py: the subcommand is the operation's name with - for _


class FakeGh:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, cmd, input=None, capture_output=True, text=True, timeout=None):
        assert cmd[:2] == ["gh", "api"], cmd
        method, path = cmd[cmd.index("-X") + 1], cmd[-1]
        self.calls.append((method, path))
        base = path.split("?")[0]
        status, data = self.routes[base]
        return subprocess.CompletedProcess(cmd, 0 if status == 200 else 1, json.dumps(data),
                                           "" if status == 200 else f"gh: error (HTTP {status})")


def test_list_drafts_through_ns(ns_root, monkeypatch, capsys):
    (ns_root / "nightshift.yaml").write_text("services:\n  code_host: github\n")
    fake = FakeGh({f"repos/{REPO}/pulls": (200, [{"number": 3, "draft": True, "head": {"ref": "task/x"},
                                                   "updated_at": "2026-12-01T00:00:00Z"}])})
    monkeypatch.setattr(subprocess, "run", fake)
    code = ns.main(["--root", str(ns_root), "--role", "steward", "code", "list-drafts", "--repo", REPO])
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert out["drafts"] == [{"number": 3, "branch": "task/x", "updated_at": "2026-12-01T00:00:00Z"}]
    assert [m for m, _ in fake.calls] == ["GET"]
