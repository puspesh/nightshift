"""Code host adapter for GitHub, through gh REST calls (``gh api``).

Interface: docs/adapters.md, "code_host" and "Effect hooks". Commands:
docs/cli.md, "code". Python standard library only; the one outside tool is
the ``gh`` CLI, already signed in wherever a thread runs.

What it does, and what it never does:

- Reads (``pr-state``, ``find-merge``, ``commit-log``, ``merge-check``,
  ``capabilities``, and the steward's ``list-branches``, ``list-drafts``,
  ``search-code`` and ``commits-by-path``) are plain GET calls, retried at most 3 times with backoff on
  ``rate`` or ``down`` failures.
- Internal writes (``create-branch``, ``open-pr``) are called directly and
  never retried.
- ``merge`` is the one effect. It runs only under an open intent (written by
  ``ns.py effect intent``) for this repo, PR and head, by the role that wrote
  it, always as a merge commit pinned to the expected head, and is never
  retried. Recording ``done`` stays with the caller (``ns.py effect done``).
- Everything returned is raw: numbers, shas, URLs, states. Commit messages,
  PR text and comments are never returned except the parsed trailers; the one
  text from a repo is ``search-code``'s matched line, which is data (P11).

Effect hooks (called by nslib.effects, never act): ``effect_pre_check``,
``effect_search``, ``effect_check``. They know an effect only by its key
fields (``repo``, ``pr``, ``head_commit``) and the entry's ``search``
operation, never by the effect's name, so any registry entry keyed by a pull
request and its head commit gets them.

Tests replace ``TRANSPORT`` (and ``SLEEP``) to replay recorded responses.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import time
import urllib.parse
from pathlib import Path

from nslib import CheckFailed, NotEnabled, NotFound, OutsideFailure, Refused, UsageError

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
PR_RE = re.compile(r"^[1-9][0-9]*$")
TRAILER_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*): (.+)$")
READ_TRIES = 3
PER_PAGE = 100
MAX_PAGES = 20

# Replaced in tests: TRANSPORT(method, path, body) -> (status, parsed json or None).
TRANSPORT = None
SLEEP = time.sleep


# --------------------------------------------------------------------------
# Calls to the code host
# --------------------------------------------------------------------------

def _gh(method: str, path: str, body: dict | None):
    """One ``gh api`` call. Returns (status, json). Status 0 means no answer."""
    cmd = ["gh", "api", "-X", method, "-H", "Accept: application/vnd.github+json", path]
    if body is not None:
        cmd += ["--input", "-"]
    try:
        proc = subprocess.run(cmd, input=json.dumps(body) if body is not None else None,
                              capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        raise NotEnabled("the gh CLI is not installed here; the code host can't be reached")
    except subprocess.TimeoutExpired:
        return 0, None
    try:
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError:
        data = None
    if proc.returncode == 0:
        return 200, data
    m = re.search(r"\(HTTP (\d{3})\)", proc.stderr or "")
    if m:
        return int(m.group(1)), data
    if isinstance(data, dict) and str(data.get("status", "")).isdigit():
        return int(data["status"]), data
    return 0, data


def _kind(status: int, data) -> str:
    """The failure kind docs/adapters.md names: auth, rate or down."""
    msg = str((data or {}).get("message", "")).lower() if isinstance(data, dict) else ""
    if status == 429 or (status == 403 and "rate limit" in msg):
        return "rate"
    if status in (401, 403):
        return "auth"
    return "down"


def call(method: str, path: str, body: dict | None = None, *, read: bool | None = None):
    """Call the code host. Raises the nslib errors; returns parsed JSON.

    404 is NotFound; 405, 409 and 422 are the host refusing (Refused); auth,
    rate and down are OutsideFailure with the kind first in the message.
    Reads retry rate and down failures at most READ_TRIES times; writes never.
    """
    read = method == "GET" if read is None else read
    transport = TRANSPORT or _gh
    tries = READ_TRIES if read else 1
    for attempt in range(tries):
        status, data = transport(method, path, body)
        if 200 <= status < 300:
            return data
        if status == 404:
            raise NotFound(f"not found on the code host: {method} {path.split('?')[0]}")
        if status in (405, 409, 422):
            err = Refused(f"the code host refused {method} {path.split('?')[0]} (HTTP {status})")
            err.result = {"http_status": status}
            raise err
        kind = _kind(status, data)
        if kind == "auth" or attempt == tries - 1:
            err = OutsideFailure(f"{kind}: HTTP {status or 'no answer'} from the code host")
            err.result = {"failure": kind, "http_status": status or None}
            raise err
        SLEEP(2 ** attempt)
    raise AssertionError("unreachable")


def _q(value: str) -> str:
    return urllib.parse.quote(str(value), safe="")


# --------------------------------------------------------------------------
# Checks on names
# --------------------------------------------------------------------------

def check_repo(repo) -> str:
    if not isinstance(repo, str) or not REPO_RE.match(repo) or ".." in repo:
        raise UsageError(f"repo must be owner/name, got {repo!r}")
    return repo


def check_sha(sha, what="commit") -> str:
    if not isinstance(sha, str) or not SHA_RE.match(sha):
        raise UsageError(f"{what} must be a full 40-character lowercase commit sha")
    return sha


def check_pr(pr) -> int:
    if not PR_RE.match(str(pr)):
        raise UsageError(f"pr must be a positive number, got {pr!r}")
    return int(pr)


def check_branch(name, what="branch") -> str:
    bad = (not isinstance(name, str) or not name or name.startswith(("-", "/")) or name.endswith("/")
           or ".." in name or any(c.isspace() or c in "~^:?*[\\" for c in name))
    if bad:
        raise UsageError(f"{what} name {name!r} is not a valid branch name")
    return name


# --------------------------------------------------------------------------
# Operations (docs/adapters.md, code_host)
# --------------------------------------------------------------------------

def create_branch(repo: str, name: str, from_ref: str) -> dict:
    repo, name, from_ref = check_repo(repo), check_branch(name), check_branch(from_ref, "from")
    sha = call("GET", f"repos/{repo}/commits/{_q(from_ref)}")["sha"]
    out = call("POST", f"repos/{repo}/git/refs", {"ref": f"refs/heads/{name}", "sha": sha})
    return {"ref": out["ref"], "sha": out["object"]["sha"]}


def open_pr(repo: str, branch: str, base: str, title: str, body: str, draft: bool) -> dict:
    repo, branch, base = check_repo(repo), check_branch(branch), check_branch(base, "base")
    if not title.strip():
        raise UsageError("title is empty")
    out = call("POST", f"repos/{repo}/pulls",
               {"title": title, "head": branch, "base": base, "body": body, "draft": bool(draft)})
    return {"number": out["number"], "url": out["html_url"], "head_sha": out["head"]["sha"]}


def _pr(repo: str, pr: int) -> dict:
    return call("GET", f"repos/{check_repo(repo)}/pulls/{check_pr(pr)}")


def pr_state(repo: str, pr) -> dict:
    data = _pr(repo, pr)
    merged = bool(data.get("merged"))
    return {
        "number": data["number"],
        "state": "merged" if merged else data["state"],
        "draft": bool(data.get("draft")),
        "head_sha": data["head"]["sha"],
        "base": data["base"]["ref"],
        "merged": merged,
        "merge_sha": data.get("merge_commit_sha") if merged else None,
        "url": data["html_url"],
    }


def _commit(repo: str, sha: str) -> dict:
    return call("GET", f"repos/{repo}/commits/{_q(sha)}")


def merge(repo: str, pr, expected_head: str) -> dict:
    """Merge with a merge commit, pinned to the expected head. Never retried."""
    repo, pr, expected_head = check_repo(repo), check_pr(pr), check_sha(expected_head, "expected head")
    state = pr_state(repo, pr)
    if state["state"] != "open":
        raise Refused(f"PR {pr} is {state['state']}, not open")
    if state["head_sha"] != expected_head:
        err = Refused(f"PR {pr} head is {state['head_sha']}, not the expected {expected_head}")
        err.result = {"head_sha": state["head_sha"]}
        raise err
    out = call("PUT", f"repos/{repo}/pulls/{pr}/merge",
               {"sha": expected_head, "merge_method": "merge"}, read=False)
    if not out or not out.get("merged") or not SHA_RE.match(str(out.get("sha", ""))):
        raise OutsideFailure("down: the code host answered the merge without a merge commit")
    return {"merge_sha": out["sha"], "pr": pr, "head_sha": expected_head, "url": state["url"]}


def close_pr(repo: str, pr) -> dict:
    """Close an open PR without merging it (an expired request takes it out of the owner's reach).

    Closing an already closed PR is a no-op; a merged PR is refused.
    """
    repo, pr = check_repo(repo), check_pr(pr)
    state = pr_state(repo, pr)
    if state["merged"]:
        raise Refused(f"PR {pr} is merged; it can't be closed")
    if state["state"] == "open":
        out = call("PATCH", f"repos/{repo}/pulls/{pr}", {"state": "closed"}, read=False)
        if out.get("state") != "closed":
            raise OutsideFailure("down: the code host answered the close without closing the PR")
    return {"pr": pr, "state": "closed", "head_sha": state["head_sha"], "url": state["url"]}


def find_merge(repo: str, pr, head: str) -> dict:
    """Was PR merged at this head? found True, or False when certain it wasn't."""
    repo, pr, head = check_repo(repo), check_pr(pr), check_sha(head, "head")
    state = pr_state(repo, pr)
    evidence = {"pr": pr, "state": state["state"], "head_sha": state["head_sha"],
                "merge_sha": state["merge_sha"], "url": state["url"]}
    if not state["merged"]:
        # Open or closed without a merge: no merge happened.
        return {"found": False, "merge_sha": None, "evidence": evidence}
    if state["head_sha"] != head:
        # A merge pinned to `head` can't land on another head.
        return {"found": False, "merge_sha": None, "evidence": evidence}
    return {"found": True, "merge_sha": state["merge_sha"], "evidence": evidence}


def parse_trailers(message: str) -> dict:
    """``Key: value`` lines of the message's last paragraph, when every line there is one."""
    paras = [p for p in re.split(r"\n\s*\n", (message or "").strip()) if p.strip()]
    if len(paras) < 2:
        return {}
    out = {}
    for line in paras[-1].splitlines():
        m = TRAILER_RE.match(line.strip())
        if not m:
            return {}
        out[m.group(1)] = m.group(2).strip()
    return out


def commit_log(repo: str, branch: str | None = None, since: str | None = None) -> dict:
    repo = check_repo(repo)
    if branch is None:
        branch = call("GET", f"repos/{repo}")["default_branch"]
    branch = check_branch(branch)
    query = {"sha": branch, "per_page": PER_PAGE}
    if since:
        query["since"] = since
    commits, truncated = [], False
    for page in range(1, MAX_PAGES + 1):
        batch = call("GET", f"repos/{repo}/commits?" + urllib.parse.urlencode({**query, "page": page})) or []
        for c in batch:
            author = (c.get("commit") or {}).get("author") or {}
            trailers = parse_trailers((c.get("commit") or {}).get("message", ""))
            commits.append({
                "sha": c["sha"],
                "author": {"name": author.get("name"), "email": author.get("email"),
                           "login": (c.get("author") or {}).get("login")},
                "time": author.get("date"),
                "parents": [p["sha"] for p in c.get("parents") or []],
                "trailers": {k: v for k, v in trailers.items() if k.startswith("Nightshift-")},
            })
        if len(batch) < PER_PAGE:
            break
    else:
        truncated = True
    return {"repo": repo, "branch": branch, "commits": commits, "truncated": truncated}


# --------------------------------------------------------------------------
# Read-only operations for the steward's checks (steward-full T9)
#
# They only GET: nothing here creates, changes, closes, merges or deletes. Text
# they return from a repo (a matched line) is data, untrusted on a public repo
# or wherever outside people can write (P11).
# --------------------------------------------------------------------------

MAX_BRANCHES = 200     # list_branches reads one commit per branch; past this it says truncated
MAX_SEARCH_FILES = 30  # search_code reads each matched file once to find its lines
MAX_LINE = 300         # a matched line's text is cut to this many characters


def _pages(path: str, query: dict, key: str | None = None):
    """Every item of a paged GET list, at most MAX_PAGES pages. Returns (items, truncated)."""
    items = []
    for page in range(1, MAX_PAGES + 1):
        data = call("GET", f"{path}?" + urllib.parse.urlencode({**query, "per_page": PER_PAGE, "page": page}))
        batch = (data or {}).get(key) or [] if key else data or []
        items += batch
        if len(batch) < PER_PAGE:
            return items, False
    return items, True


def list_branches(repo: str) -> dict:
    """Each branch's name and last commit time: one page list, then one commit read per branch."""
    repo = check_repo(repo)
    branches, truncated = _pages(f"repos/{repo}/branches", {})
    if len(branches) > MAX_BRANCHES:
        branches, truncated = branches[:MAX_BRANCHES], True
    out = []
    for b in branches:
        sha = (b.get("commit") or {}).get("sha")
        c = call("GET", f"repos/{repo}/commits/{_q(sha)}") if sha else {}
        commit = (c or {}).get("commit") or {}
        when = (commit.get("committer") or {}).get("date") or (commit.get("author") or {}).get("date")
        out.append({"name": b.get("name"), "sha": sha, "last_commit_at": when})
    return {"repo": repo, "branches": out, "truncated": truncated}


def list_drafts(repo: str) -> dict:
    """Each open draft PR's number, branch and updated time."""
    repo = check_repo(repo)
    pulls, truncated = _pages(f"repos/{repo}/pulls", {"state": "open"})
    drafts = [{"number": p.get("number"), "branch": (p.get("head") or {}).get("ref"),
               "updated_at": p.get("updated_at")} for p in pulls if p.get("draft")]
    return {"repo": repo, "drafts": drafts, "truncated": truncated}


def _file_lines(repo: str, path: str) -> list[str]:
    data = call("GET", f"repos/{repo}/contents/{'/'.join(_q(part) for part in path.split('/'))}") or {}
    if data.get("encoding") != "base64" or not isinstance(data.get("content"), str):
        return []
    try:
        return base64.b64decode(data["content"]).decode("utf-8").splitlines()
    except (ValueError, UnicodeDecodeError):
        return []  # binary or unreadable: no lines to report


def search_code(repo: str, query: str) -> dict:
    """Each line that holds ``query`` (case ignored), by path and line number, with the line's text.

    The host's code search finds the files (its default branch only); each file is then read
    once, so line numbers come from the file itself.
    """
    repo = check_repo(repo)
    if not isinstance(query, str) or not query.strip() or any(c in query for c in "\n\r\"") or len(query) > 100:
        raise UsageError("query must be one line of plain text, at most 100 characters, without quotes")
    found, truncated = _pages("search/code", {"q": f'"{query}" repo:{repo}'}, key="items")
    paths = sorted({i.get("path") for i in found if i.get("path")})
    if len(paths) > MAX_SEARCH_FILES:
        paths, truncated = paths[:MAX_SEARCH_FILES], True
    needle, matches = query.lower(), []
    for path in paths:
        for n, line in enumerate(_file_lines(repo, path), 1):
            if needle in line.lower():
                matches.append({"path": path, "line": n, "text": line.strip()[:MAX_LINE]})
    return {"repo": repo, "query": query, "matches": matches, "truncated": truncated}


def commits_by_path(repo: str, paths, since: str) -> dict:
    """Commit ids and times that touch any of ``paths`` after ``since`` (a commit sha or a time).

    One paged list per path on the default branch; a sha is read once for its time, and that
    commit itself is left out.
    """
    repo = check_repo(repo)
    paths = [paths] if isinstance(paths, str) else list(paths or [])
    if not paths or any(not isinstance(p, str) or not p or p.startswith("/") or ".." in p.split("/")
                        for p in paths):
        raise UsageError("paths must be one or more repo-relative paths")
    if not isinstance(since, str) or not since:
        raise UsageError("since must be a commit sha or a time")
    after, skip = since, None
    if re.fullmatch(r"[0-9a-f]{7,40}", since):
        c = call("GET", f"repos/{repo}/commits/{since}") or {}
        commit = c.get("commit") or {}
        after = (commit.get("committer") or {}).get("date") or (commit.get("author") or {}).get("date")
        skip = c.get("sha")
        if not after:
            raise NotFound(f"commit {since} has no time on the code host")
    seen, truncated = {}, False
    for path in paths:
        batch, cut = _pages(f"repos/{repo}/commits", {"path": path, "since": after})
        truncated = truncated or cut
        for c in batch:
            sha = c.get("sha")
            if not sha or sha == skip:
                continue
            commit = c.get("commit") or {}
            when = (commit.get("committer") or {}).get("date") or (commit.get("author") or {}).get("date")
            entry = seen.setdefault(sha, {"sha": sha, "time": when, "paths": []})
            entry["paths"].append(path)
    commits = sorted(seen.values(), key=lambda e: (e["time"] or "", e["sha"]))
    return {"repo": repo, "since": since, "after": after, "commits": commits, "truncated": truncated}


def merge_check(repo: str, pr, reviewed: str) -> dict:
    """On top of pr_state: the merged head is the reviewed commit."""
    reviewed = check_sha(reviewed, "reviewed")
    state = pr_state(repo, pr)
    merged_head = state["head_sha"] if state["merged"] else None
    result = {"merged": state["merged"], "merged_head": merged_head, "merge_sha": state["merge_sha"],
              "matches": bool(state["merged"] and merged_head == reviewed)}
    if not result["matches"]:
        why = "not merged" if not state["merged"] else f"merged head {merged_head} is not the reviewed {reviewed}"
        err = CheckFailed(f"merge check failed for PR {state['number']}: {why}")
        err.result = result
        raise err
    return result


# --------------------------------------------------------------------------
# Effect hooks (docs/adapters.md, "Effect hooks"); they read, never act
# --------------------------------------------------------------------------

PR_KEY = ("repo", "pr", "head_commit")
SETTLE_SECONDS = 300
NOW = None  # tests may fix the clock: a callable returning an aware datetime


def _recent(written_at) -> bool:
    """Was the intent written under SETTLE_SECONDS ago? Unknown time counts as recent."""
    from datetime import datetime, timezone
    try:
        when = datetime.fromisoformat(str(written_at).replace("Z", "+00:00"))
    except ValueError:
        return True
    now = NOW() if NOW else datetime.now(timezone.utc)
    return (now - when).total_seconds() < SETTLE_SECONDS


def _pr_key(key: dict) -> tuple[str, int, str] | None:
    """repo, pr, head_commit from an effect key, or None if the key isn't a pull request's."""
    if not {"pr", "head_commit"} <= set(key):
        return None
    return check_repo(key.get("repo")), check_pr(key["pr"]), check_sha(key["head_commit"], "head_commit")


def effect_pre_check(effect_type: str, key: dict, intent: dict) -> list[str]:
    """Reasons not to go ahead. For a pull request key: canonical key, PR open at that head."""
    if not {"pr", "head_commit"} <= set(key):
        return []  # not keyed by a pull request: nothing for the code host to check
    reasons = []
    if not isinstance(key.get("repo"), str) or not REPO_RE.match(key["repo"]):
        reasons.append("key needs repo as owner/name")
    if not PR_RE.match(str(key["pr"])):
        reasons.append("key pr must be a plain positive number")
    if not isinstance(key["head_commit"], str) or not SHA_RE.match(key["head_commit"]):
        reasons.append("key head_commit must be the full 40-character lowercase sha")
    if reasons:
        return reasons
    state = pr_state(key["repo"], key["pr"])
    if state["state"] != "open":
        reasons.append(f"PR {state['number']} is {state['state']}, not open")
    elif state["head_sha"] != key["head_commit"]:
        reasons.append(f"PR {state['number']} head is {state['head_sha']}, not {key['head_commit']}")
    if state["draft"]:
        reasons.append(f"PR {state['number']} is a draft")
    return reasons


def effect_search(operation: str, key: dict, intent: dict) -> dict:
    if operation != "find_merge":
        return {"found": None, "why": f"{operation} is not a search this adapter has"}
    try:
        repo, pr, head = _pr_key(key) or (None, None, None)
    except UsageError as exc:
        return {"found": None, "why": str(exc)}
    if repo is None:
        return {"found": None, "why": "key has no pr and head_commit"}
    out = find_merge(repo, pr, head)
    if out["found"] is False and out["evidence"]["state"] == "open" and _recent(intent.get("written_at")):
        # A merge call that failed moments ago may still land; don't call it certain yet.
        return {"found": None, "evidence": out["evidence"],
                "why": f"PR is open but the intent is under {SETTLE_SECONDS}s old; recover again later"}
    return {"found": out["found"], "evidence": out["evidence"]}


def effect_check(effect_type: str, key: dict, intent: dict, done: dict) -> dict:
    """A suggested check for a pull request merge: the merge commit's PR-side parent is the head."""
    try:
        parts = _pr_key(key)
    except UsageError as exc:
        return {"result": "unverifiable", "evidence": {"why": str(exc)}}
    if parts is None:
        return {"result": "unverifiable", "evidence": {"why": "key has no pr and head_commit"}}
    repo, pr, head = parts
    state = pr_state(repo, pr)
    evidence = {"pr": pr, "state": state["state"], "head_sha": state["head_sha"], "merge_sha": state["merge_sha"]}
    if not state["merged"]:
        return {"result": "failed", "evidence": evidence}
    parents = [p["sha"] for p in _commit(repo, state["merge_sha"]).get("parents") or []]
    evidence["merge_parents"] = parents
    ok = len(parents) == 2 and parents[1] == head and state["head_sha"] == head
    return {"result": "verified" if ok else "failed", "evidence": evidence}


# --------------------------------------------------------------------------
# Commands (docs/cli.md, "code")
# --------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def _parser(sub: str) -> _Parser:
    p = _Parser(prog=f"code {sub}", add_help=False)
    p.add_argument("--factory")
    return p


def _entry_for(ctx, intent: dict) -> dict:
    """The intent's registry entry in its factory's effective rules (read, never by name)."""
    try:
        from nslib import effective
    except ImportError:
        raise NotEnabled("effective rules (nslib.effective) are not built yet")
    rules = effective.effective(ctx.root, intent.get("factory"))[0] or {}
    entry = (rules.get("effects") or {}).get(intent.get("effect_type"))
    if not isinstance(entry, dict):
        raise Refused(f"effect type {intent.get('effect_type')!r} is not in the factory's registry")
    return entry


def _open_intent(ctx, intent_id: str, repo: str, pr: int, head: str) -> dict:
    """The open intent the merge runs under, or Refused."""
    try:
        from nslib import effects
    except ImportError:
        raise NotEnabled("effect steps (nslib.effects) are not built yet")
    try:
        state = effects.effect_state(ctx.root, intent_id)
    except NotFound:
        raise Refused(f"no intent {intent_id} in the ledger")
    intent = state.get("intent") or {}
    if intent.get("kind") != "intent":
        raise Refused(f"{intent_id} is not an intent")
    entry = _entry_for(ctx, intent)
    if (entry.get("through") or {}).get("role") != "code_host" or \
            (entry.get("executor") or {}).get("operation") != "merge":
        raise Refused(f"intent {intent_id} is for {intent.get('effect_type')!r}, "
                      "whose registry entry isn't a merge through the code host")
    if state.get("result") is not None:
        raise Refused(f"intent {intent_id} already has a result ({state['result'].get('kind')})")
    if intent.get("role") != ctx.role:
        raise Refused(f"intent {intent_id} was written by {intent.get('role')}, not {ctx.role}")
    key = intent.get("key_fields") or {}
    want = {"repo": repo, "pr": str(pr), "head_commit": head}
    got = {k: str(key.get(k)) if key.get(k) is not None else None for k in want}
    if got != want:
        err = Refused(f"intent {intent_id} is for {got}, not {want}")
        err.result = {"intent_key": got}
        raise err
    return intent


def cli(argv: list[str], ctx) -> dict:
    if not argv:
        raise UsageError("code needs a subcommand")
    sub, rest = argv[0], argv[1:]
    p = _parser(sub)
    if sub == "create-branch":
        p.add_argument("--repo", required=True)
        p.add_argument("--name", required=True)
        p.add_argument("--from", dest="from_ref", required=True)
        a = p.parse_args(rest)
        return create_branch(a.repo, a.name, a.from_ref)
    if sub == "open-pr":
        p.add_argument("--repo", required=True)
        p.add_argument("--branch", required=True)
        p.add_argument("--base", required=True)
        p.add_argument("--title", required=True)
        p.add_argument("--body-file", required=True)
        p.add_argument("--draft", action="store_true")
        a = p.parse_args(rest)
        path = Path(a.body_file)
        if not path.is_file():
            raise NotFound(f"no body file {a.body_file}")
        return open_pr(a.repo, a.branch, a.base, a.title, path.read_text(encoding="utf-8"), a.draft)
    if sub == "pr-state":
        p.add_argument("--repo", required=True)
        p.add_argument("--pr", required=True)
        a = p.parse_args(rest)
        return pr_state(a.repo, a.pr)
    if sub == "merge":
        p.add_argument("--repo", required=True)
        p.add_argument("--pr", required=True)
        p.add_argument("--expected-head", required=True)
        p.add_argument("--intent", required=True)
        a = p.parse_args(rest)
        repo, pr, head = check_repo(a.repo), check_pr(a.pr), check_sha(a.expected_head, "expected head")
        _open_intent(ctx, a.intent, repo, pr, head)
        return {**merge(repo, pr, head), "intent": a.intent}
    if sub == "close-pr":
        p.add_argument("--repo", required=True)
        p.add_argument("--pr", required=True)
        a = p.parse_args(rest)
        return close_pr(a.repo, a.pr)
    if sub == "find-merge":
        p.add_argument("--repo", required=True)
        p.add_argument("--pr", required=True)
        p.add_argument("--head", required=True)
        a = p.parse_args(rest)
        return find_merge(a.repo, a.pr, a.head)
    if sub == "commit-log":
        p.add_argument("--repo", required=True)
        p.add_argument("--branch")
        p.add_argument("--since")
        a = p.parse_args(rest)
        return commit_log(a.repo, a.branch, a.since)
    if sub in ("list-branches", "list-drafts"):
        p.add_argument("--repo", required=True)
        a = p.parse_args(rest)
        return (list_branches if sub == "list-branches" else list_drafts)(a.repo)
    if sub == "search-code":
        p.add_argument("--repo", required=True)
        p.add_argument("--query", required=True)
        a = p.parse_args(rest)
        return search_code(a.repo, a.query)
    if sub == "commits-by-path":
        p.add_argument("--repo", required=True)
        p.add_argument("--path", action="append", required=True, dest="paths")
        p.add_argument("--since", required=True)
        a = p.parse_args(rest)
        return commits_by_path(a.repo, a.paths, a.since)
    if sub == "merge-check":
        p.add_argument("--repo", required=True)
        p.add_argument("--pr", required=True)
        p.add_argument("--reviewed", required=True)
        a = p.parse_args(rest)
        return merge_check(a.repo, a.pr, a.reviewed)
    if sub == "capabilities":
        p.parse_args(rest)
        man = getattr(ctx, "adapter", None) or {}
        return {k: man.get(k) for k in ("adapter", "operations", "capabilities", "setup", "limits")}
    if sub == "watch-pr":
        raise UsageError("watch_pr is the lead thread's own PR subscription, not a command; "
                         "where nothing watches, call `code pr-state` when the reminder fires")
    raise UsageError(f"unknown code subcommand {sub!r}")
