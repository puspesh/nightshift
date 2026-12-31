"""A stand-in for the ``gh`` CLI's ``gh api`` REST calls, backed by a JSON state file.

The end-to-end test puts a ``gh`` wrapper for this file first on PATH, so the
real code host adapter, unpacked from the skill zip, runs its real ``gh api``
calls and error parsing against a made-up repo. Only the REST paths the
adapter uses are served; anything else fails the test loudly.

State (``$FAKE_GH_STATE``): repos by address, each with its default branch,
branch tips, commits and pull requests, plus a log of every call. The test
uses ``push``, ``owner_merge`` and ``load``/``save`` to act as the people and
agents that change the repo outside ns.py. Commits are dated with the
test's clock (``$FAKE_GH_NOW``, or the state's ``now``), so ``--since``
reads work as on the real code host.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

T0 = "2026-12-30T09:00:00Z"


def load(path) -> dict:
    return json.loads(Path(path).read_text())


def save(path, state: dict) -> None:
    Path(path).write_text(json.dumps(state, indent=1, sort_keys=True))


def new_state(address: str, default_branch: str, branches: list[str]) -> dict:
    """A repo with one root commit, and every branch pointing at it."""
    state = {"repos": {}, "calls": [], "n": 0}
    repo = {"default_branch": default_branch, "branches": {}, "commits": {}, "prs": {}, "next_pr": 1}
    state["repos"][address] = repo
    root = _commit(state, repo, [], "Initial commit", "owner")
    for b in [default_branch, *branches]:
        repo["branches"][b] = root
    return state


def _commit(state, repo, parents, message, who) -> str:
    state["n"] += 1
    sha = hashlib.sha1(f"{state['n']}:{message}:{parents}".encode()).hexdigest()
    repo["commits"][sha] = {
        "parents": parents, "message": message, "login": who, "n": state["n"],
        "author": {"name": "Example Owner", "email": "1234567+example-owner@users.noreply.github.com",
                   "date": state.get("now") or T0},
    }
    return sha


def push(state, address, branch, message, who="example-owner", start=None) -> str:
    """A commit on top of ``branch`` (made from ``start`` if the branch doesn't exist)."""
    repo = state["repos"][address]
    base = repo["branches"].get(branch) or repo["branches"][start]
    sha = _commit(state, repo, [base], message, who)
    repo["branches"][branch] = sha
    return sha


def _merge(state, repo, pr: dict, who: str) -> str:
    base, head = repo["branches"][pr["base"]], repo["branches"][pr["head"]]
    sha = _commit(state, repo, [base, head], f"Merge pull request #{pr['number']}", who)
    repo["branches"][pr["base"]] = sha
    pr.update(state="closed", merged=True, merge_commit_sha=sha, head_sha=head)
    return sha


def owner_merge(state, address, number) -> str:
    """The owner merges a PR on the code host's site (no ns.py involved)."""
    repo = state["repos"][address]
    return _merge(state, repo, repo["prs"][str(number)], "example-owner")


# --------------------------------------------------------------------------
# Serving gh api


def _pr_json(address, repo, pr) -> dict:
    head = pr["head_sha"] if pr.get("merged") else repo["branches"][pr["head"]]
    return {"number": pr["number"], "state": pr["state"], "draft": pr["draft"], "merged": pr.get("merged", False),
            "merge_commit_sha": pr.get("merge_commit_sha"),
            "head": {"sha": head, "ref": pr["head"]}, "base": {"ref": pr["base"]},
            "html_url": f"https://code.example.invalid/{address}/pull/{pr['number']}"}


def _commit_json(sha, c) -> dict:
    return {"sha": sha, "parents": [{"sha": p} for p in c["parents"]], "author": {"login": c["login"]},
            "commit": {"message": c["message"], "author": c["author"]}}


def _ancestors(repo, tip) -> list[str]:
    seen, todo = [], [tip]
    while todo:
        s = todo.pop(0)
        if s in seen:
            continue
        seen.append(s)
        todo += repo["commits"][s]["parents"]
    return seen


def serve(state, method: str, path: str, body):
    """(status, json) for one REST call."""
    url = urllib.parse.urlsplit(path)
    query = dict(urllib.parse.parse_qsl(url.query))
    if method == "GET" and url.path == "search/code":
        return 200, {"total_count": 0, "incomplete_results": False, "items": []}  # no file contents here: nothing matches
    m = re.match(r"^repos/([^/]+/[^/]+)(/.*)?$", url.path)
    if not m or m.group(1) not in state["repos"]:
        return 404, {"message": "Not Found", "status": "404"}
    address, rest, repo = m.group(1), m.group(2) or "", state["repos"][m.group(1)]
    if method == "GET" and rest == "":
        return 200, {"full_name": address, "default_branch": repo["default_branch"]}
    if method == "GET" and rest == "/commits":
        tip = repo["branches"].get(query.get("sha", repo["default_branch"]))
        if tip is None:
            return 404, {"message": "No commit found", "status": "404"}
        shas = _ancestors(repo, tip)
        if query.get("since"):
            shas = [s for s in shas if repo["commits"][s]["author"]["date"] >= query["since"]]
        shas.sort(key=lambda s: (repo["commits"][s]["author"]["date"], repo["commits"][s]["n"]), reverse=True)
        page, per = int(query.get("page", 1)), int(query.get("per_page", 30))
        return 200, [_commit_json(s, repo["commits"][s]) for s in shas[(page - 1) * per:page * per]]
    m2 = re.match(r"^/commits/(.+)$", rest)
    if method == "GET" and m2:
        ref = urllib.parse.unquote(m2.group(1))
        sha = repo["branches"].get(ref, ref)
        if sha not in repo["commits"]:
            return 404, {"message": "No commit found", "status": "404"}
        return 200, _commit_json(sha, repo["commits"][sha])
    if method == "GET" and rest in ("/branches", "/pulls"):  # one page holds everything here
        if int(query.get("page") or 1) > 1:
            return 200, []
        if rest == "/branches":
            return 200, [{"name": b, "commit": {"sha": s}} for b, s in sorted(repo["branches"].items())]
        return 200, [_pr_json(address, repo, pr) for _, pr in sorted(repo["prs"].items())
                     if pr["state"] == query.get("state", "open")]
    if method == "POST" and rest == "/git/refs":
        name = body["ref"].removeprefix("refs/heads/")
        if name in repo["branches"]:
            return 422, {"message": "Reference already exists", "status": "422"}
        repo["branches"][name] = body["sha"]
        return 201, {"ref": body["ref"], "object": {"sha": body["sha"]}}
    if method == "POST" and rest == "/pulls":
        if body["head"] not in repo["branches"] or body["base"] not in repo["branches"]:
            return 422, {"message": "Validation Failed", "status": "422"}
        n = repo["next_pr"]
        repo["next_pr"] += 1
        repo["prs"][str(n)] = {"number": n, "head": body["head"], "base": body["base"], "state": "open",
                               "draft": bool(body.get("draft")), "title": body["title"]}
        return 201, _pr_json(address, repo, repo["prs"][str(n)])
    m3 = re.match(r"^/pulls/(\d+)(/merge)?$", rest)
    if m3 and m3.group(1) in repo["prs"]:
        pr = repo["prs"][m3.group(1)]
        if method == "GET" and not m3.group(2):
            return 200, _pr_json(address, repo, pr)
        if method == "PUT" and m3.group(2):
            if pr["state"] != "open":
                return 405, {"message": "Pull Request is not mergeable", "status": "405"}
            if body.get("merge_method") != "merge":
                return 405, {"message": "Merge method not allowed", "status": "405"}
            if body.get("sha") != repo["branches"][pr["head"]]:
                return 409, {"message": "Head branch was modified", "status": "409"}
            sha = _merge(state, repo, pr, "example-owner")
            return 200, {"merged": True, "sha": sha, "message": "Pull Request successfully merged"}
    return 404, {"message": f"fake gh has no route for {method} {path}", "status": "404"}


def main(argv: list[str]) -> int:
    if argv[:1] != ["api"]:
        print(f"fake gh: only `gh api` is served, got {argv}", file=sys.stderr)
        return 2
    method, path, body = "GET", None, None
    args = argv[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-X":
            method, i = args[i + 1], i + 2
        elif a == "-H":
            i += 2
        elif a == "--input":
            body = json.loads(sys.stdin.read() or "null") if args[i + 1] == "-" else None
            i += 2
        else:
            path, i = a, i + 1
    state_path = os.environ["FAKE_GH_STATE"]
    state = load(state_path)
    state["calls"].append([method, path])
    state["now"] = os.environ.get("FAKE_GH_NOW") or state.get("now")
    status, data = serve(state, method, path, body)
    save(state_path, state)
    print(json.dumps(data))
    if 200 <= status < 300:
        return 0
    print(f"gh: {data.get('message')} (HTTP {status})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
