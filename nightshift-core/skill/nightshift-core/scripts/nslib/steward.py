"""The steward's core checks (T13): ``steward check`` and ``steward run``.

The steward is the orchestrator's helper that a schedule wakes each day
(roles/steward.md). It compares what happened with what the records say
and flags anything unexplained. It never fixes, approves or starts
anything: each flag becomes an ``ask-orchestrator`` request.

The core checks (docs/cli.md, "steward and index"):

- ``commits``: commits on each code repo's base branch (the factory's
  ``tools.<code host>.options.base_branch`` for that repo, else its default
  branch) against the ledger, through the code host interface at the
  repo's ``repo_settings`` address, for factories whose type declares a
  code host. A merge on the main line needs a ledger event that names its
  commit; an agent commit (one with a ``Nightshift-Run`` trailer) pushed
  straight to that branch is flagged too.
- ``approvals``: each approval event since the last run is re-checked from
  its cited source. A ``pr:<n>@<commit>`` source is read through the code
  host; a tap, card or message source can only be read by the steward
  itself, so it is listed under ``to_confirm`` (roles/steward.md says how).
  What the steward read of a tap comes back in ``--from`` as ``taps`` and is
  judged here (``judge_taps``): one that matches is confirmed at once. An
  approval that fails there is a flag naming its ``events``; those leave
  ``to_confirm`` and are ``followed`` through the flag's request until the
  owner's answer settles them (``follow`` below, plan core-follow-ups-4 D2).
- ``records``: every record file against its template (``record check``).
- ``checkpoints``: checkpoints at or over 4 KB.
- ``schedules``: ``status/schedules.json`` against applied changes and the
  config, through the same list ``status rebuild`` builds (report schedules
  only once an applied change switched them on). The schedules the platform really holds are compared by the
  steward itself and handed in with ``steward run --from``.
- ``task-actors``: task changes by anyone but the label's lead, from the
  task store's own history when its adapter records the actor, else by
  comparing the store with each lead's status.json.

One more check comes with announcements (plan announcements v2, "Who reads,
when"), run with the core ones but kept out of ``CHECKS``, which lists the
core six:

- ``announcements``: an urgent announcement still unacked by a live thread
  in its audience after its resend; a chain renewed more than twice; an
  announcement for a factory nightshift.yaml no longer lists. It reads
  through nslib.announce, so "active", "for" and the ack names mean what
  ``announce`` means by them.

And one with temporary factories (plan factory-end, "Temporary factories"):

- ``end-condition``: a temporary factory whose ``ends_when`` ``factory
  end-check`` finds met, met for more than a day, with no end change
  proposed. "Met since" is dated in ``_met_since``; the check carries it in
  its ``met_since`` so the next run knows when a goal was first seen met.

And five with the full steward (plan steward-full, "New checks"): ``stale-docs``,
``handovers``, ``tool-grants``, ``plans-store`` and ``cleanups``, below with their rules.

Every check reads only through records, the ledger and the adapters, and
names service roles, never providers, so it works the same for any factory.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets as _secrets
import urllib.parse
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from . import NotEnabled, NotFound, NsError, Refused, UsageError, adapters, hashing, ledger, records

CHECKS = ("commits", "approvals", "records", "checkpoints", "schedules", "task-actors", "announcements",
          "end-condition", "stale-docs", "handovers", "tool-grants", "plans-store", "cleanups", "rules",
          "incidents", "task-stores", "deploys")
MAX_RENEWALS = 2
GUARD = timedelta(minutes=30)
CLOSED = ("answer", "withdrawn", "expired")
SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
RECORD_DIRS = ("requests", "changes", "agents", "steward", "ledger", "factories")
STARTED = ".started"


# --------------------------------------------------------------------------
# Seams: config and adapters (tests replace these two)
# --------------------------------------------------------------------------

def nightshift(ctx) -> dict:
    p = Path(ctx.root) / "nightshift.yaml"
    if not p.is_file():
        return {}
    data = records.parse_yaml(p.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def rules(ctx, factory: str) -> dict:
    """A factory's effective rules, through ``config effective``."""
    from . import effective
    return effective.cli(["effective", "--factory", factory], ctx).get("effective") or {}


def adapter(ctx, role: str, factory: str | None):
    """(manifest, call) for a service role's adapter, where call(argv) runs one operation."""
    name = adapters.name_for(ctx, role, factory)
    folder = adapters.find(role, name)
    man = adapters.manifest(folder)
    module = adapters.load(folder)
    actx = SimpleNamespace(**vars(ctx))
    actx.adapter, actx.adapter_dir = man, folder
    on_top = tuple(getattr(module, "ON_TOP", ()))  # commands of its own beyond the operations (docs/cli.md, "tasks")
    man = {**man, "on_top": on_top}

    def call(argv):
        if argv[0] not in on_top and not adapters.has_operation(man, argv[0].replace("-", "_")):
            raise NotEnabled(f"{role} adapter {name} has no {argv[0].replace('-', '_')} operation")
        return module.cli(list(argv), actx)

    return man, call


def relay_keys(ctx) -> list | None:
    """The relay's open keys and those closed in the last 7 days (``relay keys``), or None when
    nightshift.yaml has no relay block (every project until the relay's platform plan)."""
    from . import relay
    try:
        relay.block(ctx.root)
    except NotFound:
        return None
    return relay.keys(ctx)["keys"]


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _flag(check, what, evidence=None, factory=None) -> dict:
    out = {"check": check, "what": what}
    if factory:
        out["factory"] = factory
    if evidence:
        out["evidence"] = evidence
    return out


def _factories(ctx, ns) -> list[str]:
    return [f for f in (ns.get("factories") or []) if isinstance(f, str)]


def _declares(rules_: dict, role: str) -> bool:
    """True if a factory's type or config names the service role."""
    svc = rules_.get("services") or {}
    if isinstance(svc, dict):
        for key in ("required", "optional"):
            if role in (svc.get(key) or []):
                return True
    return any(isinstance(t, dict) and t.get("role") == role for t in (rules_.get("tools") or {}).values())


def _scope_places(rules_: dict) -> set:
    places = set((rules_.get("scope") or {}).keys())
    for area in rules_.get("areas") or []:
        if isinstance(area, dict):
            places |= set((area.get("scope") or {}).keys())
    return places


def _base_branches(rules_: dict) -> dict:
    """{repo: branch} from the factory's code host tools' options.base_branch (docs/adapters.md)."""
    out = {}
    for t in (rules_.get("tools") or {}).values():
        if isinstance(t, dict) and t.get("role") == "code_host":
            for repo, branch in ((t.get("options") or {}).get("base_branch") or {}).items():
                out.setdefault(repo, branch)
    return out


def code_repos(ctx, ns) -> tuple[list, list]:
    """([{repo, factory, address, branch}], notes): every code repo of every factory with a code host.

    ``address`` comes from nightshift.yaml ``repo_settings`` (None when the repo has no entry, which
    the checks flag: an address is never guessed); ``branch`` is the factory's base branch for that
    repo (its code host tool's ``options.base_branch``), or None for the repo's default branch. The
    one lookup both the ``commits`` and the ``approvals`` checks use."""
    repos, notes = [], []
    known = set(ns.get("repos") or [])
    settings = ns.get("repo_settings") or {}
    for f in _factories(ctx, ns):
        try:
            r = rules(ctx, f)
        except (ImportError, NsError) as exc:
            notes.append(f"{f}: config effective failed ({exc})")
            continue
        if not _declares(r, "code_host"):
            continue
        mine = sorted(_scope_places(r) & known)
        if not mine:
            notes.append(f"{f}: declares a code host but no repo from nightshift.yaml is in its scope")
        branches = _base_branches(r)
        for repo in mine:
            entry = settings.get(repo) if isinstance(settings.get(repo), dict) else {}
            repos.append({"repo": repo, "factory": f, "address": entry.get("address") or None,
                          "branch": branches.get(repo)})
    return repos, notes


def _no_address(check: str, r: dict) -> dict:
    return _flag(check, f"{r['repo']} has no address in nightshift.yaml repo_settings, so it wasn't read",
                 f"factory {r['factory']}, repo {r['repo']}", r["factory"])


def _branch_name(r: dict) -> str:
    return f"{r['repo']}'s {r['branch']} branch" if r["branch"] else f"{r['repo']}'s default branch"


MERGE_EVIDENCE = ("merge_sha", "object_id")


def _commit_id(value):
    v = str(value or "").strip().lower()
    return v if SHA_RE.match(v) else None


def explained_shas(root) -> set:
    """Commit ids the ledger accounts for as merges, read only from the fields that hold one.

    - an effect result (``done``, ``done-by-owner``): its evidence ``merge_sha`` or
      ``object_id``, and the commit of a ``pr:<n>@<commit>`` source;
    - an owner's approval whose source is ``pr:<n>@<commit>`` (a merge that is the approval).
    Free text (notes, other events) never explains a merge, and an intent only says what
    an agent was about to do.
    """
    out = set()
    for e in ledger.events(root, kind=("done", "done-by-owner", "approval")):
        src = e.get("source") if isinstance(e.get("source"), dict) else {}
        if e.get("kind") == "approval":
            if e.get("approved_by") in (None, "owner") and src.get("kind") == "pr":
                out.add(_commit_id(src.get("commit")))
            continue
        ev = e.get("evidence") if isinstance(e.get("evidence"), dict) else {}
        out |= {_commit_id(ev.get(k)) for k in MERGE_EVIDENCE}
        if src.get("kind") == "pr":
            out.add(_commit_id(src.get("commit")))
    out.discard(None)
    return out


def _known(sha: str, shas: set) -> bool:
    """A full commit id must match exactly; a shorter one recorded in the ledger matches as a prefix."""
    sha = sha.lower()
    return any(sha == s if len(s) >= 40 else sha.startswith(s) for s in shas)


def _trailers(commit: dict) -> dict:
    t = commit.get("trailers") or {}
    if isinstance(t, list):
        pairs = [str(x).split(":", 1) for x in t if ":" in str(x)]
        t = {k.strip(): v.strip() for k, v in pairs}
    return {str(k).lower(): v for k, v in t.items()} if isinstance(t, dict) else {}


def main_line(commits: list) -> list:
    """The first-parent chain from the newest tip: the commits that landed on the branch itself."""
    by_sha = {c.get("sha"): c for c in commits if c.get("sha")}
    parents = {p for c in commits for p in (c.get("parents") or [])}
    tips = [c for s, c in by_sha.items() if s not in parents]
    if not tips:
        return list(by_sha.values())
    tip = max(tips, key=lambda c: str(c.get("time") or ""))
    line, seen, c = [], set(), tip
    while c is not None and c.get("sha") not in seen:
        seen.add(c.get("sha"))
        line.append(c)
        ps = c.get("parents") or []
        c = by_sha.get(ps[0]) if ps else None
    return line


def last_run_at(ctx):
    data = records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}
    return data.get("run_at")


# --------------------------------------------------------------------------
# The checks. Each returns (checks entry, flags, extra result fields).
# --------------------------------------------------------------------------

def check_commits(ctx, ns, since):
    repos, notes = code_repos(ctx, ns)
    if not repos:
        return {"result": "skipped", "detail": "; ".join(notes) or "no factory declares a code host"}, [], {}
    shas = explained_shas(ctx.root)
    flags, read = [], []
    seen = set()
    for r in repos:
        repo, factory = r["repo"], r["factory"]
        if not r["address"]:
            if ("no-address", repo) not in seen:
                seen.add(("no-address", repo))
                flags.append(_no_address("commits", r))
            continue
        if (r["address"], r["branch"]) in seen:
            continue
        seen.add((r["address"], r["branch"]))
        argv = ["commit-log", "--repo", r["address"]] + (["--branch", r["branch"]] if r["branch"] else []) \
            + (["--since", since] if since else [])
        try:
            _, call = adapter(ctx, "code_host", factory)
            answer = call(argv)
            commits = answer.get("commits") or []
        except NotEnabled as exc:
            notes.append(f"{repo}: can't read the commit log ({exc}); {_branch_name(r)} isn't compared with the ledger")
            continue
        except NsError as exc:
            flags.append(_flag("commits", f"couldn't read {repo}'s commit log"
                                + (f" for {r['branch']}" if r["branch"] else ""), f"{exc.name}: {exc}", factory))
            continue
        read.append(_branch_name(r))
        if answer.get("truncated"):
            notes.append(f"{repo}: the commit log was cut short, so the oldest commits since the last run weren't compared")
        for c in main_line(commits):
            sha = str(c.get("sha") or "")
            if _known(sha, shas):
                continue
            if len(c.get("parents") or []) >= 2:
                flags.append(_flag("commits", f"merge on {_branch_name(r)} with no ledger event",
                                   f"commit {sha}", factory))
            elif "nightshift-run" in _trailers(c):
                flags.append(_flag("commits", f"agent commit pushed straight to {_branch_name(r)}",
                                   f"commit {sha}, run {_trailers(c)['nightshift-run']}", factory))
    if not read and not flags:
        return {"result": "skipped", "detail": "; ".join(notes)}, [], {}
    detail = f"compared {', '.join(read) or 'no repo'} with the ledger" + (f"; {'; '.join(notes)}" if notes else "")
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


def _pr_merged_at(ctx, repos, pr, commit) -> tuple[bool, list]:
    """(merged, problems): does any of these repos show PR ``pr`` merged at ``commit``?

    ``problems`` lists each code host call that failed; a failed call is never read as an answer.
    A PR the repo doesn't have (not found) is an answer: not merged there."""
    problems, asked = [], set()
    for r in repos:
        if r["address"] in asked:
            continue
        asked.add(r["address"])
        try:
            _, call = adapter(ctx, "code_host", r["factory"])
            st = call(["pr-state", "--repo", r["address"], "--pr", str(pr)])
        except NotFound:
            continue  # an answer: no such PR in this repo
        except NsError as exc:
            problems.append(f"{r['address']}: {exc.name}: {exc}")
            continue
        m = str(st.get("merge_sha") or "")
        if st.get("merged") and m and (m.startswith(commit) or commit.startswith(m)):
            return True, []
    return False, problems


def _approval_factory(ctx, e: dict):
    """The approval's factory, else the factory of the request it answers."""
    if e.get("factory"):
        return e["factory"]
    path = records.find_by_id(ctx.root, str(e.get("request") or "")) if e.get("request") else None
    return (records.read(path)[0] or {}).get("factory") if path else None


def check_approvals(ctx, ns, since, confirmed=()):
    evs = ledger.events(ctx.root, kind="approval", since=since)
    if not evs:
        return {"result": "pass", "detail": "no approval since the last run"}, [], {"to_confirm": []}
    repos, _ = code_repos(ctx, ns)
    flags, to_confirm = [], []
    for e in evs:
        eid, factory = e.get("id"), e.get("factory")
        if e.get("approved_by") not in (None, "owner"):
            flags.append(_flag("approvals", f"approval {eid} was not given by the owner",
                               f"{e['path']}: approved_by {e.get('approved_by')}", factory))
            continue
        try:
            src = ledger.parse_source(e.get("source"))
        except UsageError as exc:
            flags.append(_flag("approvals", f"approval {eid} cites no checkable source", f"{e['path']}: {exc}", factory))
            continue
        if src["kind"] == "pr":
            # The PR is looked up only in the repos of the approval's own factory, by address.
            factory = _approval_factory(ctx, e)
            mine = [r for r in repos if r["factory"] == factory]
            missing = [r for r in mine if not r["address"]]
            if missing:
                flags += [_no_address("approvals", r) for r in missing]
                continue
            if not mine:
                flags.append(_flag("approvals", f"approval {eid} cites a PR, but its factory has no code repo",
                                   f"{e['path']}: {e.get('source')}, factory {factory}", factory))
                continue
            merged, problems = _pr_merged_at(ctx, mine, src["pr"], src["commit"])
            if merged:
                continue
            if problems:
                flags.append(_flag("approvals", f"couldn't check approval {eid} on the code host",
                                   f"{e['path']}: {e.get('source')}; " + "; ".join(problems), factory))
            else:
                flags.append(_flag("approvals", f"approval {eid} cites a merge the code host doesn't show",
                                   f"{e['path']}: {e.get('source')}", factory))
        elif src["kind"] in ("tap", "card", "message"):
            if eid not in confirmed:
                entry = {"event": eid, "source": e.get("source"), "path": e["path"]}
                if src["kind"] in ("tap", "card") and e.get("option"):
                    entry["option"] = e["option"]  # checked in step 1 (roles/steward.md)
                to_confirm.append(entry)
        else:
            flags.append(_flag("approvals", f"approval {eid} cites a {src['kind']} source, not the owner's word",
                               f"{e['path']}: {e.get('source')}", factory))
    detail = f"{len(evs)} approval(s) re-checked"
    if to_confirm:
        detail += f"; {len(to_confirm)} to confirm by reading the source"
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {"to_confirm": to_confirm}


def _card_problem(ask, number_card, reading):
    """Why the tapped card isn't the one that asked ``ask``, the approval's request, or None. ``number_card``
    is the (number, card id) of its ``asked`` event. The card's id, when that event has one, must be the
    tap's ``decision_id``; without one, the card's question must name the request's number."""
    number, card = number_card or (None, None)
    if card:
        return None if card == reading["decision_id"] else f"it is on another card than request {ask}'s"
    if number and re.search(rf"(?<![\w-]){re.escape(number)}(?![\w-])", reading["question"]):
        return None
    return f"its card doesn't name request {ask} ({number or 'no number given'})"


def judge_taps(ctx, since, readings, skip=()) -> tuple[list, list, list]:
    """(confirmed, failed, unread) for the approvals that cite a tap the steward read (``taps`` in --from).

    ``readings`` maps a tap's message id to what the steward read of it. It is judged for each approval still
    to confirm: one since ``since`` or in last run's ``to_confirm``, not in ``skip`` and not followed through a
    request, which only the owner's answer settles. The tap must be the
    owner's, on the card that asked the approval's request, with the option the event records, and that option
    must approve. ``confirmed`` lists the event ids that pass; ``failed`` a flag naming its event for each
    mismatch or missing tap; ``unread`` a flag for each tap that couldn't be read, whose approval stays in
    ``to_confirm``. A tap no approval cites exits 2."""
    if not readings:
        return [], [], []
    last = records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}
    pending = {t.get("event") for t in last.get("to_confirm") or [] if isinstance(t, dict)}
    pending |= {e.get("id") for e in ledger.events(ctx.root, kind="approval", since=since)}
    pending -= {f.get("event") for f in last.get("followed") or [] if isinstance(f, dict)}
    asked = {e.get("request"): (e.get("number"), e.get("card")) for e in ledger.events(ctx.root, kind="asked")}
    confirmed, failed, unread, cited = [], [], [], set()
    for e in ledger.events(ctx.root, kind="approval"):
        key = _source_key(e.get("source"))
        tap = key[len("tap:"):] if key and key.startswith("tap:") else None
        if tap not in readings:
            continue
        cited.add(tap)
        eid, r = e.get("id"), readings[tap]
        if eid not in pending or eid in skip or e.get("approved_by") not in (None, "owner"):
            continue
        evidence = f"{e['path']}: {key}"
        if r["result"] == "read":
            problems = [
                None if r["by_owner"] else "the tap isn't the owner's",
                _card_problem(e.get("request"), asked.get(e.get("request")), r),
                None if e.get("option") == r["option"] else "the tapped option isn't the recorded one",
                None if r["approves"] else "the tapped option doesn't approve",
            ]
            problems = [p for p in problems if p]
            if not problems:
                confirmed.append(eid)
                continue
            what = f"approval {eid} isn't what its tap says: {'; '.join(problems)}"
            evidence += (f"; recorded option {e.get('option')!r}, tapped {r['option']!r} on card "
                         f"{r['decision_id']} asking {r['question']!r}")
        elif r["result"] == "missing":
            what = f"approval {eid} cites a tap that doesn't exist"
        else:
            what = f"approval {eid} cites a tap that couldn't be read"
        # An unread tap's flag names no factory, like carry_unconfirmed's the next day, so both join one request.
        unreadable = r["result"] == "unreadable"
        fl = _flag("approvals", what, evidence, None if unreadable else _approval_factory(ctx, e))
        fl.update({"_source": key, "_event": eid})
        if unreadable:
            unread.append(fl)
        else:
            failed.append({**fl, "events": [eid]})
    unknown = sorted(set(readings) - cited)
    if unknown:
        raise UsageError(f"taps in --from: no approval cites {', '.join(unknown)}")
    return confirmed, failed, unread


def _record_files(root: Path):
    for top in RECORD_DIRS:
        base = root / top
        if base.is_dir():
            for p in sorted(base.rglob("*.md")):
                if not any(part.startswith(".") for part in p.relative_to(root).parts):
                    if not (top == "factories" and len(p.relative_to(base).parts) > 1
                            and p.relative_to(base).parts[1] in ("type", "context", "plans")):
                        yield p


def check_records(ctx, ns, since):
    root = Path(ctx.root)
    flags, n = [], 0
    for p in _record_files(root):
        relpath = p.relative_to(root).as_posix()
        if records.kind_of(relpath)[0] is None:
            continue
        n += 1
        for f in records.check_record(ctx, p):
            if str(f.get("problem", "")).startswith("checkpoint is"):
                continue  # the checkpoints check reports size
            what = f"{f['path']}: {f['field'] + ' ' if f.get('field') else ''}{f['problem']}"
            flags.append(_flag("records", f"record doesn't match its template: {what}", f["path"],
                               _factory_of(relpath)))
    return {"result": "flag" if flags else "pass", "detail": f"{n} record(s) checked"}, flags, {}


def _factory_of(relpath: str):
    parts = relpath.split("/")
    return parts[1] if parts[0] == "factories" and len(parts) > 2 else None


def check_checkpoints(ctx, ns, since):
    flags, n = [], 0
    base = Path(ctx.root) / "agents"
    for p in sorted(base.glob("*/state.md")) if base.is_dir() else []:
        n += 1
        size = p.stat().st_size
        if size >= records.CHECKPOINT_MAX:
            role = p.parent.name
            agent = records.find_agent(ctx.root, role) or {}
            flags.append(_flag("checkpoints", f"{role} checkpoint over 4 KB",
                               f"{p.relative_to(ctx.root).as_posix()} is {size} bytes", agent.get("factory")))
    return {"result": "flag" if flags else "pass", "detail": f"{n} checkpoint(s) checked"}, flags, {}


def check_schedules(ctx, ns, since):
    from . import status
    path = Path(ctx.root) / "status" / "schedules.json"
    current = (records.read_json(path, {}) or {}).get("schedules") or []
    applied = {e.get("change") for e in ledger.events(ctx.root, kind="change")}
    flags = []
    for s in current:
        if s.get("change") not in applied:
            flags.append(_flag("schedules", f"schedule {s.get('id')} has no applied change behind it",
                               f"status/schedules.json: change {s.get('change')}", s.get("factory")))
    notes, findings = [], []
    expected = status.build_schedules(ctx, notes, findings)["schedules"]
    for f in findings:
        flags.append(_flag("schedules", f"schedule {f.get('what')}: {f.get('problem')}", "config"))
    have = {s.get("id") for s in current}
    want = {s["id"] for s in expected}
    for sid in sorted(have - want):
        flags.append(_flag("schedules", f"schedule {sid} is in status/schedules.json but not in the config",
                           "status/schedules.json"))
    for sid in sorted(want - have):
        flags.append(_flag("schedules", f"schedule {sid} is in the config but not in status/schedules.json",
                           "config"))
    detail = f"{len(current)} schedule(s) checked" + (f"; {'; '.join(sorted(set(notes)))}" if notes else "")
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


def _leads(ctx, factory, rules_) -> set:
    out = {a.get("role") for a in records.load_agents(ctx.root)
           if a.get("kind") == "lead" and a.get("factory") == factory}
    out |= {n for n, a in (rules_.get("agents") or {}).items() if isinstance(a, dict) and a.get("kind") == "lead"}
    return out


def _lead_status_tasks(root: Path, factory: str) -> dict | None:
    fdir = root / "factories" / factory
    files = sorted(fdir.glob("status*.json")) if fdir.is_dir() else []
    if not files:
        return None
    out = {}
    for p in files:
        for t in (records.read_json(p, {}) or {}).get("tasks") or []:
            out[t.get("id")] = t.get("stage")
    return out


def _raised_writes(hists: dict):
    """Whether a store with a local database (docs/adapters.md, "Other writers") may hold this change: the
    orchestrator's, at a factory's end or a migrate, under a raised lead number no lead had written under."""
    first: dict = {}
    for h in (h for hist in hists.values() for h in hist if h.get("actor") != "orchestrator" and h.get("at")):
        number, at = h.get("lead_number"), records.parse_time(h["at"])
        first[number] = min(first.get(number, at), at)

    def allowed(h):
        number = h.get("lead_number")
        return (h.get("actor") == "orchestrator" and isinstance(number, int) and number >= 2 and bool(h.get("at"))
                and (number not in first or first[number] >= records.parse_time(h["at"])))

    return allowed


def check_task_actors(ctx, ns, since):
    since_t = records.parse_time(since) if since else None
    flags, notes, n = [], [], 0
    for f in _factories(ctx, ns):
        try:
            r = rules(ctx, f)
            man, call = adapter(ctx, "task_store", f)
            tasks = call(["list", "--factory", f]).get("tasks") or []
        except NotEnabled as exc:
            notes.append(f"{f}: {exc}")
            continue
        except (ImportError, NsError) as exc:
            flags.append(_flag("task-actors", f"couldn't read {f}'s tasks", f"{getattr(exc, 'name', 'error')}: {exc}", f))
            continue
        leads = _leads(ctx, f, r)
        if (man.get("capabilities") or {}).get("records_actor"):
            hists = {t["id"]: call(["get", t["id"], "--factory", f]).get("history") or [] for t in tasks}
            allowed = _raised_writes(hists) if "confirm" in man.get("on_top", ()) else lambda h: False
            for t in tasks:
                n += 1
                for h in hists[t["id"]]:
                    if since_t and h.get("at") and records.parse_time(h["at"]) < since_t:
                        continue
                    if h.get("actor") not in leads and not allowed(h):
                        flags.append(_flag("task-actors", f"task {t['id']} changed by {h.get('actor')}, not {f}'s lead",
                                           f"task history at {h.get('at')}: {h.get('change')}", f))
        else:
            seen = _lead_status_tasks(Path(ctx.root), f)
            if seen is None:
                notes.append(f"{f}: no status.json to compare the task store with")
                continue
            for t in tasks:
                n += 1
                if t.get("stage") == "done" and t["id"] not in seen:
                    continue
                if seen.get(t["id"]) != t.get("stage"):
                    flags.append(_flag("task-actors", f"task {t['id']} is {t.get('stage')} in the store but "
                                       f"{seen.get(t['id']) or 'missing'} in the lead's status",
                                       f"factories/{f}/status.json", f))
    detail = f"{n} task(s) checked" + (f"; {'; '.join(notes)}" if notes else "")
    if not n and notes and not flags:
        return {"result": "skipped", "detail": detail}, [], {}
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


def check_announcements(ctx, ns, since):
    """The three announcement findings, each on active announcements only."""
    from . import NotFound, announce
    anns = [a for a in announce.all_announcements(ctx.root, ctx.now) if a["state"] == "active"]
    if not anns:
        return {"result": "pass", "detail": "no active announcement"}, [], {}
    factories = set(_factories(ctx, ns))
    renewed = {a.get("renews") for a in anns}
    flags = []
    for ann in anns:
        aid, factory = ann["id"], announce._factory_of(ann)
        path = f"announcements/{aid}/announcement.md"
        known = factory if factory in factories else None
        resent = [e for e in ann["events"] if e.get("action") == "resent"]
        if ann.get("urgency") == "urgent" and resent \
                and ctx.now - records.parse_time(resent[-1]["written_at"]) >= announce.RESEND_AFTER:
            acks = announce._acks(ctx.root, aid)
            missing = [a for a in announce._live(ctx.root, ann) if announce.ack_name(a) not in acks]
            if missing:
                who = ", ".join(f"{a['role']} ({a['thread']})" for a in missing)
                flags.append(_flag("announcements", f"urgent announcement {aid} still unacked after its resend",
                                   f"{path}: resent {resent[-1]['written_at']}; not acked by {who}", known))
        if ann.get("renews") and aid not in renewed:  # the newest in its chain only
            try:
                n = announce._renewals(ctx.root, ann["renews"])
            except NotFound:
                n = 1
            if n > MAX_RENEWALS:
                flags.append(_flag("announcements", f"announcement {aid} ends a chain renewed {n} times",
                                   f"{path}: renews {ann['renews']}", known))
        if factory and factory not in factories:
            flags.append(_flag("announcements", f"announcement {aid} is for factory {factory}, "
                               "which nightshift.yaml no longer lists", f"{path}: audience {ann['audience']}"))
    detail = f"{len(anns)} active announcement(s) checked"
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


END_GRACE = timedelta(days=1)
_GONE = ("rejected", "expired", "rolled-back")


def _end_proposed(root: Path, factory: str) -> str | None:
    """The id of an end (or remove) change covering the factory that is still live, or None."""
    for p in sorted((root / "changes").glob("*.md")) if (root / "changes").is_dir() else []:
        try:
            fields, _ = records.read(p)
        except NsError:
            continue
        if fields.get("status") in _GONE:
            continue
        end = fields.get("end") or {}
        ends = [e.get("factory") for e in (fields.get("remove") or {}).get("ends") or [] if isinstance(e, dict)]
        if end.get("factory") == factory or factory in ends:
            return fields.get("id") or p.stem
    return None


def _met_since(ctx, factory: str, result: dict, before: dict):
    """When a met condition became met, as far as the records show (a datetime).

    date: the start of that date in the project's time zone. tasks_done: the newest stage_since of
    the lead's task rows, when the last one reached done. goal_met: the lead's status keeps only the
    latest reading, so the earliest of its measured_at and the time an earlier steward run first
    saw the condition met (carried in this check's ``met_since``).
    """
    from . import endcheck
    ends = rules(ctx, factory).get("ends_when") or {}
    form = result["ends_when"]
    if form == "date":
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo((nightshift(ctx) or {}).get("time_zone") or "UTC")
        except Exception:  # noqa: BLE001 - as endcheck: an unknown zone falls back to UTC
            zone = timezone.utc
        return datetime.combine(date.fromisoformat(str(ends["date"])), time(0), tzinfo=zone)
    statuses = endcheck._statuses(ctx.root, factory)
    if form == "tasks_done":
        times = [records.parse_time(t["stage_since"]) for st in statuses for t in st.get("tasks") or []
                 if t.get("stage_since")]
        return max(times) if times else None
    goal = ends.get("goal_met")
    times = [records.parse_time(g["measured_at"]) for st in statuses for g in st.get("goals") or []
             if endcheck._goal_id(g.get("goal")) == goal and g.get("measured_at")]
    latest = max(times) if times else ctx.now
    seen = before.get(factory)
    return min(latest, records.parse_time(seen)) if seen else latest


def check_end_condition(ctx, ns, since):
    """A temporary factory whose ends_when has been met for more than a day, with no end change proposed."""
    from . import endcheck
    root = Path(ctx.root)
    prev = next((c for c in (records.read_json(root / "steward" / "latest.json", None) or {}).get("checks") or []
                 if isinstance(c, dict) and c.get("check") == "end-condition"), {})
    before = prev.get("met_since") if isinstance(prev.get("met_since"), dict) else {}
    flags, met_since, temporary = [], {}, 0
    for factory in _factories(ctx, ns):
        if rules(ctx, factory).get("lifetime") != "temporary":
            continue
        temporary += 1
        result = endcheck.check(ctx, factory)
        if not result["met"]:
            continue
        start = _met_since(ctx, factory, result, before)
        met_since[factory] = records.now_iso(SimpleNamespace(now=start or ctx.now))
        if start is None or ctx.now - start <= END_GRACE or _end_proposed(root, factory):
            continue
        flags.append(_flag("end-condition", "a temporary factory's ends_when has been met for more than a day "
                           "and no end change is proposed",
                           f"factory end-check: {result['evidence']}; met since {met_since[factory]}", factory))
    detail = f"{temporary} temporary factory(ies) checked, {len(met_since)} with ends_when met"
    return {"result": "flag" if flags else "pass", "detail": detail, "met_since": met_since}, flags, {}


# --------------------------------------------------------------------------
# The steward-full checks (plan steward-full, "New checks"): stale-docs, handovers, tool-grants,
# plans-store. Each reads what the core already reads (index, flow, plans, other_model) and flags.
# --------------------------------------------------------------------------

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ][0-9:.]+(?:Z|[+-]\d{2}:?\d{2})?)?")
SHA_WORD = re.compile(r"\b[0-9a-f]{7,40}\b")
TOOL_WORD = re.compile(r"\btool:([a-z][a-z0-9_-]*)")
MAX_EVIDENCE = 5


def _verified(value):
    """(commit, cutoff time) from a doc's ``verified_against``: a commit, a date or both.

    A date alone counts as the end of that day in UTC, so a change made the same day doesn't trip
    the check; a full time counts as given. Either part may be missing (None)."""
    text = value.isoformat() if isinstance(value, (date, datetime)) else str(value or "")
    m = DATE_RE.search(text)
    cutoff = None
    if m:
        stamp = m.group(0)
        if len(stamp) == 10:
            cutoff = datetime.combine(date.fromisoformat(stamp) + timedelta(days=1), time(0), tzinfo=timezone.utc)
        else:
            try:
                cutoff = records.parse_time(stamp.replace(" ", "T"))
            except (NsError, ValueError):
                cutoff = None
    rest = text[:m.start()] + text[m.end():] if m else text
    sha = SHA_WORD.search(rest)
    return (sha.group(0) if sha else None), cutoff


def _watch_targets(entries, where, repos) -> tuple[dict, list, list]:
    """({repo: [paths]}, [project file patterns], [ledger kinds]) from a doc's ``watch``.

    ``<repo>:<path>`` (a repo from nightshift.yaml, the same form as ``where``) is a repo path;
    ``event:<kind>`` a ledger event kind; a plain path is in the doc's own repo when its ``where``
    names one, else in project files."""
    home = None
    if isinstance(where, str) and ":" in where and where.split(":", 1)[0] in repos:
        home = where.split(":", 1)[0]
    by_repo, files, kinds = {}, [], []
    for raw in entries if isinstance(entries, list) else [entries]:
        w = str(raw or "").strip()
        if not w:
            continue
        place, _, rest = w.partition(":")
        if rest and place == "event":
            kinds.append(rest)
        elif rest and place in repos:
            by_repo.setdefault(place, []).append(rest)
        elif home:
            by_repo.setdefault(home, []).append(w)
        else:
            files.append(w)
    return by_repo, files, kinds


def _repo_reader(ctx, ns, repo, factory):
    """The code repo entry (from ``code_repos``) that reads ``repo``: the doc's factory first."""
    found = [r for r in code_repos(ctx, ns)[0] if r["repo"] == repo]
    return next((r for r in found if r["factory"] == factory), found[0] if found else None)


def check_stale_docs(ctx, ns, since):
    """A context doc whose watched path or event is newer than its ``verified_against``."""
    from . import index
    root = Path(ctx.root)
    repos = set(ns.get("repos") or [])
    flags, n = [], 0
    for _, docs in index.collect(root):
        for d in docs:
            if d.get("problem", "").startswith("unreadable"):
                continue  # the index lists it as unreadable; the records check reads it
            fields, _ = records.read(root / d["doc"])
            watch = fields.get("watch")
            if not watch:
                continue
            n += 1
            factory = _factory_of(d["doc"])
            owner = fields.get("owner") or "no owner"
            va = fields.get("verified_against")
            commit_id, cutoff = _verified(va)
            if not commit_id and not cutoff:
                flags.append(_flag("stale-docs", f"context doc {d['doc']} watches {_list_of(watch)} but has no "
                                   f"verified_against, so nobody can tell when it was last checked (owner {owner})",
                                   d["doc"], factory))
                continue
            by_repo, files, kinds = _watch_targets(watch, fields.get("where"), repos)
            newer, problems = [], []
            for repo, paths in sorted(by_repo.items()):
                r = _repo_reader(ctx, ns, repo, factory)
                if r is None:
                    problems.append(f"can't run: no factory's code host reads {repo}")
                    continue
                if not r["address"]:
                    flags.append(_no_address("stale-docs", r))
                    continue
                since_ = commit_id or records.now_iso(SimpleNamespace(now=cutoff))
                try:
                    _, call = adapter(ctx, "code_host", r["factory"])
                    answer = call(["commits-by-path", "--repo", r["address"], "--since", since_]
                                  + [x for p in paths for x in ("--path", p)])
                except NotEnabled:
                    problems.append("can't run: code host has no commits_by_path")
                    continue
                except NsError as exc:
                    problems.append(f"couldn't read {repo}'s commits ({exc.name}: {exc})")
                    continue
                for c in answer.get("commits") or []:
                    newer.append(f"{repo} commit {c.get('sha')} ({', '.join(c.get('paths') or [])})")
            if (files or kinds) and not cutoff:
                problems.append("its verified_against has no date to compare project files or events with")
            elif files or kinds:
                for pattern in files:
                    for p in sorted(root.glob(pattern)) if not pattern.startswith("/") and ".." not in pattern else []:
                        if p.is_file() and datetime.fromtimestamp(p.stat().st_mtime, timezone.utc) > cutoff:
                            newer.append(f"{p.relative_to(root).as_posix()} changed "
                                         f"{records.now_iso(SimpleNamespace(now=datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)))}")
                for kind in kinds:
                    if kind not in ledger.kinds():
                        problems.append(f"watches unknown ledger event kind {kind!r}")
                        continue
                    for e in ledger.events(root, kind=kind, since=cutoff):
                        if e.get("written_at") and records.parse_time(e["written_at"]) > cutoff:
                            newer.append(f"ledger event {e.get('id')} ({kind})")
            for why in problems:
                flags.append(_flag("stale-docs", f"context doc {d['doc']} {why} (owner {owner})",
                                   f"{d['doc']}: watch {_list_of(watch)}", factory))
            if newer:
                more = f" and {len(newer) - MAX_EVIDENCE} more" if len(newer) > MAX_EVIDENCE else ""
                flags.append(_flag("stale-docs", f"context doc {d['doc']} is stale: {len(newer)} change(s) to what it "
                                   f"watches since its verified_against {va}; its owner {owner} writes a lesson",
                                   "; ".join(newer[:MAX_EVIDENCE]) + more, factory))
    return {"result": "flag" if flags else "pass", "detail": f"{n} watched context doc(s) checked"}, flags, {}


def _list_of(value) -> str:
    return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)


def check_handovers(ctx, ns, since):
    """A hand-off intake item that no lead's status file shows in ``taken`` within the queue limit."""
    from . import flow
    root = Path(ctx.root)
    since_t = records.parse_time(since) if since else None
    defaults = flow.default_limits(root)
    flags, n = [], 0
    for f in _factories(ctx, ns):
        items = [i for i in flow._md_records(root / "factories" / f / "intake") if i.get("kind") == "hand-off"]
        if not items:
            continue
        limit = {**defaults, **flow._merge_limits(rules(ctx, f).get("stage_wait_limits"))}.get("queue")
        taken = {}
        for st in flow._statuses(root, f):
            for entry in st.get("taken") or []:
                if entry.get("intake"):
                    taken.setdefault(entry["intake"], entry)
        for item in items:
            n += 1
            iid = item.get("id")
            queued = flow._t(item.get("triaged_at") or item.get("received_at"))
            if not queued or limit is None:
                continue
            due = queued + timedelta(seconds=limit)
            entry = taken.get(iid)
            path = f"factories/{f}/intake/{iid}.md"
            sender = f"from {item.get('from_factory')} task {item.get('from_task')}"
            if entry is None:
                if ctx.now > due:
                    flags.append(_flag("handovers", f"hand-off {iid} ({sender}) not taken by {f}'s lead within its "
                                       f"queue limit", f"{path}: queued {records.now_iso(SimpleNamespace(now=queued))}, "
                                       f"limit {limit}s, no taken entry in the lead's status", f))
                continue
            at = flow._t(entry.get("at"))
            if at and at > due and (since_t is None or at >= since_t):
                flags.append(_flag("handovers", f"hand-off {iid} ({sender}) was {entry.get('decision')} by {f}'s lead "
                                   f"after its queue limit", f"{path}: queued "
                                   f"{records.now_iso(SimpleNamespace(now=queued))}, limit {limit}s, "
                                   f"{entry.get('decision')} {entry.get('at')}", f))
    return {"result": "flag" if flags else "pass", "detail": f"{n} hand-off(s) checked"}, flags, {}


def _agent_entry(rules_: dict, role: str) -> dict:
    agents = rules_.get("agents") or {}
    entry = agents.get(role) or agents.get(re.sub(r"-\d+$", "", str(role or ""))) or {}
    return entry if isinstance(entry, dict) else {}


def _granted(rules_: dict, role: str) -> set:
    """Tool names granted to a role (a relay route ``tool:route`` grants its tool)."""
    return {str(g).split(":")[0] for g in _agent_entry(rules_, role).get("tools") or []}


def _run_files(root: Path, factory: str):
    base = root / "factories" / factory / "runs"
    for month in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        for p in sorted(month.glob("*.md")):
            if not p.name.startswith("."):
                yield p


def check_tool_grants(ctx, ns, since):
    """A run record entry using a tool its role isn't granted in the factory's rules.

    Read: ``other_model_calls`` (checked with ask-model's own grant rule), ``tool:<name>`` in a
    timeline note, and the intents among its ledger events (the effect's ``through`` role or
    connector must be one of the writer's granted tools). The core keeps no reader for older
    rules, so this compares with the rules in force now; when a change was applied after the run
    started, the evidence says so."""
    from . import other_model
    root = Path(ctx.root)
    since_t = records.parse_time(since) if since else None
    flags, n = [], 0

    def recent(at):
        return since_t is None or not at or records.parse_time(at) >= since_t

    for f in _factories(ctx, ns):
        files = list(_run_files(root, f))
        if not files:
            continue
        rules_ = rules(ctx, f)
        tools = rules_.get("tools") or {}
        changes = [e for e in ledger.events(root, kind="change") if e.get("factory") in (f, None)]
        for p in files:
            run, _ = records.read(p)
            n += 1
            rel = p.relative_to(root).as_posix()
            role = run.get("role")
            started = (run.get("trigger") or {}).get("at")
            later = [e.get("change") or e.get("id") for e in changes
                     if started and e.get("written_at") and records.parse_time(e["written_at"]) > records.parse_time(started)]
            note = f"; rules changed since the run started ({', '.join(map(str, later))}), checked against the rules in force now" \
                if later else ""
            for call_ in run.get("other_model_calls") or []:
                if not isinstance(call_, dict) or not recent(call_.get("at")):
                    continue
                try:
                    other_model._grant(rules_, role, call_.get("tool"))
                except Refused as exc:
                    flags.append(_flag("tool-grants", f"run {run.get('id')} used tool {call_.get('tool')} without a grant: {exc}",
                                       f"{rel}: other_model_calls at {call_.get('at')}, effect {call_.get('effect')}{note}", f))
            for step in run.get("timeline") or []:
                if not isinstance(step, dict) or not recent(step.get("at")):
                    continue
                for name in TOOL_WORD.findall(str(step.get("note") or "")):
                    if name not in _granted(rules_, role):
                        flags.append(_flag("tool-grants", f"run {run.get('id')} names tool {name}, which {role} isn't granted",
                                           f"{rel}: timeline at {step.get('at')}{note}", f))
            for eid in run.get("ledger_events") or []:
                path = records.find_by_id(root, str(eid))
                if path is None:
                    continue
                e, _ = records.read(path)
                if e.get("kind") != "intent" or not recent(e.get("written_at")):
                    continue
                through = ((rules_.get("effects") or {}).get(e.get("effect_type")) or {}).get("through")
                if not isinstance(through, dict):
                    continue  # done by hand, or an effect type the rules don't list (the commits and records checks see those)
                need = ("role", through["role"]) if through.get("role") else ("connector", through.get("connector"))
                mine = _granted(rules_, e.get("role"))
                if not any(isinstance(tools.get(t), dict) and tools[t].get(need[0]) == need[1] for t in mine):
                    flags.append(_flag("tool-grants", f"{e.get('role')} did {e.get('effect_type')} in run {run.get('id')} "
                                       f"with no granted tool for the {need[1]} {need[0]}",
                                       f"{rel}: ledger event {eid}{note}", f))
    return {"result": "flag" if flags else "pass", "detail": f"{n} run record(s) checked"}, flags, {}


PLAN_ID = re.compile(r"^([a-z0-9]+(?:-[a-z0-9]+)*)/v([0-9]+)(?:/|$)")
PLANS_DONE = ("running", "done")


def check_plans_store(ctx, ns, since):
    """A task a plan made that the task store lacks, and a store task no plan or intake item explains.

    A plan explains a task when the lead's status lists it, a frozen copy of it is in project files,
    or a run record names it (a run started by an intake item names the plan it made). A plan's
    tasks are read from its frozen work-plan.md with the parser ``tasks from-plan`` uses; a plan
    whose table isn't in project files (a code plan in its repo) is compared one way only.

    A lead's status may list only the versions it runs: a closed task of an older version of a
    listed plan is explained, since the newer version carried or superseded it. An open one is
    still a flag. Flags are grouped per plan version, one flag naming its tasks."""
    from . import flow, plans
    root = Path(ctx.root)
    flags, notes, n = [], [], 0
    for f in _factories(ctx, ns):
        try:
            _, call = adapter(ctx, "task_store", f)
            listed = [t for t in call(["list", "--factory", f]).get("tasks") or [] if isinstance(t, dict)]
            stored = {t.get("id") for t in listed}
            closed = {t.get("id") for t in listed if t.get("stage") == "done"}
        except NotEnabled as exc:
            notes.append(f"{f}: {exc}")
            continue
        known, running = set(), set()
        for st in flow._statuses(root, f):
            for pl in st.get("plans") or []:
                key = (pl.get("slug"), int(pl.get("version") or 0))
                known.add(key)
                if pl.get("status") in PLANS_DONE:
                    running.add(key)
        pdir = root / "factories" / f / "plans"
        for v in sorted(pdir.glob("*/v*")) if pdir.is_dir() else []:
            if v.is_dir() and v.name[1:].isdigit():
                known.add((v.parent.name, int(v.name[1:])))
        for p in _run_files(root, f):
            m = PLAN_ID.match(str(records.read(p)[0].get("plan") or ""))
            if m:
                known.add((m.group(1), int(m.group(2))))
        for slug, version in sorted(running):
            table = pdir / slug / f"v{version}" / "work-plan.md"
            if not table.is_file():
                notes.append(f"{f}: plan {slug}/v{version}'s table isn't in project files, so its tasks weren't counted")
                continue
            fp, _ = plans._from_plan(ctx, f)
            missing = []
            for row in fp.read_table(table.read_text(encoding="utf-8")):
                n += 1
                tid = f"{slug}/v{version}/{row['id']}"
                if tid not in stored:
                    missing.append(str(row["id"]))
            if len(missing) == 1:
                flags.append(_flag("plans-store", f"task {slug}/v{version}/{missing[0]} of plan {slug}/v{version} is "
                                   f"missing from {f}'s task store",
                                   f"factories/{f}/plans/{slug}/v{version}/work-plan.md row {missing[0]}", f))
            elif missing:
                flags.append(_flag("plans-store", f"{len(missing)} tasks of plan {slug}/v{version} are missing from "
                                   f"{f}'s task store: {', '.join(missing)}",
                                   f"factories/{f}/plans/{slug}/v{version}/work-plan.md rows {', '.join(missing)}", f))
        newest: dict = {}
        for slug, version in known:
            newest[slug] = max(newest.get(slug, 0), version)
        unexplained: dict = {}
        for tid in sorted(t for t in stored if t):
            n += 1
            m = PLAN_ID.match(tid)
            if m and (m.group(1), int(m.group(2))) in known:
                continue
            if m and tid in closed and newest.get(m.group(1), 0) > int(m.group(2)):
                continue  # an older version's closed task: the newer version carried or superseded it
            key = f"{m.group(1)}/v{m.group(2)}" if m else tid
            unexplained.setdefault(key, []).append(tid)
        for key, tids in sorted(unexplained.items()):
            later = f"; v{newest[key.split('/')[0]]} is listed, but these are still open" \
                if "/" in key and newest.get(key.split("/")[0], 0) > int(key.split("/v")[1]) else ""
            what = (f"task {tids[0]} in {f}'s task store has no plan or intake item behind it" if len(tids) == 1 else
                    f"{len(tids)} tasks of {key} in {f}'s task store have no plan or intake item behind them: "
                    f"{', '.join(t.rsplit('/', 1)[-1] for t in tids)}")
            flags.append(_flag("plans-store", what,
                               f"task store list for {f}; no status plan, frozen plan or run record names {key}{later}", f))
    detail = f"{n} task(s) compared" + (f"; {'; '.join(notes)}" if notes else "")
    if not n and notes and not flags:
        return {"result": "skipped", "detail": detail}, [], {}
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


def _confirming_stores(ctx, ns):
    """(factory, call) for each factory whose task store has generations to confirm."""
    for f in _factories(ctx, ns):
        try:
            man, call = adapter(ctx, "task_store", f)
        except NotEnabled:
            continue
        if "confirm" in man["on_top"]:
            yield f, call


def confirm_stores(ctx) -> None:
    """The steward's run reads back every generation no second session has confirmed (docs/adapters.md,
    "Confirming a write"). A store that can't be read is the ``task-stores`` check's to flag."""
    for f, call in _confirming_stores(ctx, nightshift(ctx)):
        try:
            call(["confirm", "--factory", f])
        except (NsError, OSError):
            pass


def check_task_stores(ctx, ns, since):
    """A store with a local database: what its saves in project files show (docs/adapters.md).

    Asks the orchestrator to act on: a generation newer than the one in use that doesn't check out, and
    conflicts (writes no generation holds) that no earlier report named. The rest are health items (standing
    flags): generations still unconfirmed, older bad ones, two restores from one parent, writes that wait for the lead's next start, known conflicts."""
    prev = records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}
    named = str([x.get("evidence") for k in ("flags", "standing") for x in prev.get(k) or []
                 if isinstance(x, dict) and x.get("check") == "task-stores"])
    flags, notes = [], []

    def add(f, what, names, standing):
        fl = _flag("task-stores", what, f"factories/{f}/task-store/: {', '.join(names)}", f)
        flags.append({**fl, "standing": True} if standing else fl)

    for f, call in _confirming_stores(ctx, ns):
        try:
            h = call(["health", "--factory", f])
        except (NsError, OSError) as exc:
            flags.append(_flag("task-stores", f"couldn't read {f}'s task store", str(exc), f))
            continue
        notes.append(f"{f}: {h['generations']} generation(s), the newest {h['newest_bytes']} bytes")
        if h["unconfirmed"]:
            add(f, f"{len(h['unconfirmed'])} save(s) of {f}'s task store are unconfirmed", h["unconfirmed"], True)
        for newer in (True, False):
            bad = [f"{b['generation']} ({b['why']})" for b in h["bad"] if b["newer"] == newer]
            if bad:
                add(f, f"{len(bad)} save(s) of {f}'s task store, {'newer' if newer else 'older'} than the one in use, "
                       "don't check out", bad, not newer)
        if h["shared_parents"]:
            add(f, f"{f}'s task store was restored twice from one save", [p["parent"] for p in h["shared_parents"]], True)
        if h["pending"]:
            add(f, f"{len(h['pending'])} task write(s) of {f} wait for its lead's next start to save them", h["pending"], True)
        lost = [f"{c['entry']} ({c['operation']} {c['task']})" for c in h["conflicts"]]
        if lost:
            add(f, f"{len(lost)} task write(s) in {f}'s journal are in no save: the lead re-applies or drops each",
                lost, all(c["entry"] in named for c in h["conflicts"]))
    if not notes and not flags:
        return {"result": "pass", "detail": "no task store with a local database"}, [], {}
    return {"result": "flag" if flags else "pass", "detail": "; ".join(notes)}, flags, {}


CLEANUP_AGE = timedelta(days=14)
MAX_LISTED = 20


def _open_task_keys(ctx, factory) -> list[str] | None:
    """Lowercase keys an open task's branch or draft would carry: its id's ``<slug>-<row>`` (and the id).

    None when the task store can't be read, so nothing is listed as unexplained by mistake."""
    try:
        _, call = adapter(ctx, "task_store", factory)
        tasks = call(["list", "--factory", factory]).get("tasks") or []
    except (NotEnabled, NsError, ImportError):
        return None
    keys = []
    for t in tasks:
        if t.get("stage") == "done" or not t.get("id"):
            continue
        tid = str(t["id"]).lower()
        m = re.match(r"^([a-z0-9-]+)/v[0-9]+/(t[0-9.]+)$", tid)
        keys += [tid] + ([f"{m.group(1)}-{m.group(2)}"] if m else [])
    return keys


def _named(name: str, keys: list[str]) -> bool:
    low = str(name or "").lower()
    return any(k in low for k in keys)


def _default_branch(call, address):
    """(name or None, tip sha) of the repo's default branch, read through the code host's commit_log, or
    None when it can't be read (an error, or no tip). A branch on that tip, or of that name, is the default."""
    try:
        answer = call(["commit-log", "--repo", address])
    except NsError:
        return None
    tip = ((main_line(answer.get("commits") or []) or [{}])[0]).get("sha")
    return (answer.get("branch"), tip) if tip else None


def check_cleanups(ctx, ns, since):
    """Branches and draft PRs older than 14 days with no open task naming them: one flag listing all.

    Read through the code host's list_branches and list_drafts. A protected branch is never listed
    (decision D3): the repo's default branch (its name and tip, from commit_log, read once an old
    branch or draft is found) and the factory's base branches. When the default branch can't be read,
    nothing in that repo is listed and a "can't run" flag names the repo: a protected branch is never
    guessed. Nothing is deleted: the orchestrator raises one owner to-do with the list (decision D1)."""
    repos, notes = code_repos(ctx, ns)
    if not repos:
        return {"result": "skipped", "detail": "; ".join(notes) or "no factory declares a code host"}, [], {}
    cutoff = ctx.now - CLEANUP_AGE
    old, flags, seen, read = [], [], set(), 0
    for r in repos:
        if not r["address"]:
            if ("no-address", r["repo"]) not in seen:
                seen.add(("no-address", r["repo"]))
                flags.append(_no_address("cleanups", r))
            continue
        if r["address"] in seen:
            continue
        seen.add(r["address"])
        keys = _open_task_keys(ctx, r["factory"])
        if keys is None:
            notes.append(f"{r['factory']}: its task store can't be read, so {r['repo']} wasn't checked")
            continue
        _, call = adapter(ctx, "code_host", r["factory"])
        keep = set(_base_branches(_rules_or_none(ctx, r["factory"]) or {}).values())
        found = []  # (branch name, its sha or None, the line)
        for op, argv in (("list_branches", ["list-branches"]), ("list_drafts", ["list-drafts"])):
            try:
                answer = call(argv + ["--repo", r["address"]])
            except NotEnabled:
                flags.append(_flag("cleanups", f"can't run: code host has no {op}",
                                   f"old branches and drafts in {r['repo']} weren't listed", r["factory"]))
                continue
            except NsError as exc:
                flags.append(_flag("cleanups", f"couldn't list {r['repo']}'s {op[5:]}", f"{exc.name}: {exc}",
                                   r["factory"]))
                continue
            read += 1
            if op == "list_branches":
                found += [(b.get("name"), b.get("sha"), f"branch {b.get('name')} (last commit {b['last_commit_at']})")
                          for b in answer.get("branches") or []
                          if b.get("last_commit_at") and b.get("name") not in keep
                          and records.parse_time(b["last_commit_at"]) < cutoff and not _named(b.get("name"), keys)]
            else:
                found += [(d.get("branch"), None, f"draft PR {d.get('number')} on {d.get('branch')} "
                                                  f"(updated {d.get('updated_at')})")
                          for d in answer.get("drafts") or []
                          if d.get("updated_at") and d.get("branch") not in keep
                          and records.parse_time(d["updated_at"]) < cutoff and not _named(d.get("branch"), keys)]
        if not found:
            continue
        default = _default_branch(call, r["address"])
        if default is None:
            flags.append(_flag("cleanups", f"can't run: {r['repo']}'s default branch can't be read",
                               f"nothing in {r['repo']} was listed, so the default branch is never guessed "
                               "(code host commit_log)", r["factory"]))
            continue
        name, tip = default
        old += [(r, line) for b, s, line in found if (name is None or b != name) and s != tip]
    if old:
        factories = {r["factory"] for r, _ in old}
        listed = [f"{r['repo']}: {what}" for r, what in old]
        more = f"; and {len(listed) - MAX_LISTED} more" if len(listed) > MAX_LISTED else ""
        flags.append(_flag("cleanups", f"{len(listed)} branch(es) and draft PR(s) older than 14 days with no open "
                           f"task: {'; '.join(listed[:MAX_LISTED])}{more}. The owner deletes each by hand; "
                           "no agent deletes them",
                           "code host list_branches and list_drafts, against the open tasks in the task store",
                           factories.pop() if len(factories) == 1 else None))
    detail = f"{read} list(s) read" + (f"; {'; '.join(notes)}" if notes else "")
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


# --------------------------------------------------------------------------
# rules: approvals under a standing approval rule (approval-rules S7)
# --------------------------------------------------------------------------

REVIEW_ROUNDS_MAX = 2  # more than this on one task is a bad outcome for a plan approved under a rule


def _rule_at(rule_evs: list, rule_id: str, when) -> tuple[str | None, dict | None]:
    """(action, event) of the rule's newest ledger event at or before ``when``; (None, None) if none."""
    before = [e for e in rule_evs if e.get("rule") == rule_id and records.parse_time(e["written_at"]) <= when]
    return (before[-1].get("action"), before[-1]) if before else (None, None)


def _plan_effects(ctx, factory: str, plan: str) -> tuple[set, list]:
    """(intent ids the plan's run records name, their timelines' entries) from the factory's run records."""
    from . import rules as rule_mod
    ids_, timeline = set(), []
    for r in rule_mod._run_records(ctx.root, factory, plan):
        if "unreadable" in r:
            continue
        ids_.update(e for e in r.get("ledger_events") or [] if isinstance(e, str))
        timeline += [s for s in r.get("timeline") or [] if isinstance(s, dict)]
    return ids_, timeline


def _bad_outcomes(ctx, approval: dict, factory: str, plan: str, events: list, registry: dict, samples: dict) -> list:
    """What went wrong on a plan approved under a rule: the four outcomes design.md names."""
    from . import effects
    found = []
    mine, timeline = _plan_effects(ctx, factory, plan)
    for e in events:
        if e.get("kind") == "failed" and e.get("effect_id") in mine:
            found.append(f"failed check {e['id']} on its effect {e['effect_id']}")
    rounds = {}
    for s in timeline:
        task = str(s.get("task") or "")
        if s.get("stage") == "review" and task.startswith(plan + "/"):
            rounds[task] = rounds.get(task, 0) + 1
    found += [f"{n} review rounds on task {t}" for t, n in sorted(rounds.items()) if n > REVIEW_ROUNDS_MAX]
    released = set()  # the release ids (the field named after each release_kind) of the plan's done effects
    for eid in mine:
        try:
            st = effects.effect_state(ctx.root, eid)
        except NsError:
            continue
        entry = registry.get((st["intent"] or {}).get("effect_type")) or {}
        kind = entry.get("release_kind")
        if st["result"] and kind and kind != "none":
            value = (st["result"].get("evidence") or {}).get(kind)
            if value not in (None, "", [], {}):
                released.add(str(value))
    if released:
        for e in events:
            if e.get("kind") not in ("done", "done-by-owner"):
                continue
            entry = registry.get(e.get("effect_type")) or {}
            if entry.get("release_kind") != "rollback":
                continue
            try:
                key = effects.effect_state(ctx.root, e["effect_id"])["intent"].get("key_fields") or {}
            except NsError:
                continue
            hit = sorted(released & {str(v) for v in key.values()})
            if hit:
                found.append(f"rollback {e['effect_id']} of its release {hit[0]}")
    from .auto import _declined  # the owner's decline, in the one form both checks read
    for req in samples.get(approval["id"], []):
        for e in events:
            if e.get("kind") == "answer" and e.get("request") == req and _declined(e.get("answer")):
                found.append(f"the owner rejected its sample request {req} ({e['id']})")
    return found


def _sample_requests(ctx) -> dict:
    """{approval event id: [request ids]}: the requests raised for sampled approvals.

    The link, written once here: the request the orchestrator raises for a sampled approval names the
    approval's ledger event id in its ``evidence`` (a value of the map, an item of the list, or the value).
    roles/orchestrator.md, which raises it, says the same (approval-rules T5)."""
    out = {}
    d = Path(ctx.root) / "requests"
    for p in sorted(d.glob("*.md")) if d.is_dir() else []:
        try:
            fields, _ = records.read(p)
        except NsError:
            continue
        ev = fields.get("evidence")
        values = ev.values() if isinstance(ev, dict) else ev if isinstance(ev, list) else [ev]
        for v in values:
            if isinstance(v, str) and v:
                out.setdefault(v, []).append(fields.get("id") or p.stem)
    return out


def check_rules(ctx, ns, since):
    """Approvals under a standing approval rule (``approved_by: AR-n``), from the ledger. It only reports:
    suspending a rule is the orchestrator's (``rule suspend``).

    1. An approval under a rule that was suspended, revoked or expired at the approval's time, read from the
       rule's ledger events in order (the rule file's current status isn't enough).
    2. A bad outcome on a plan approved under a rule that is still active: a failed check on one of its
       effects, more than 2 review rounds on one of its tasks, a rollback of one of its releases, or the
       owner overturning its approval (an answer ``rejected`` or ``rejected: <reason>`` on its sample request;
       any other answer, or none, isn't one).
    3. A sampled approval with no request raised for it (a request whose evidence names the approval).
    """
    from . import effective
    from . import rules as rule_mod
    events = ledger.events(ctx.root)
    approvals = [e for e in events if e.get("kind") == "approval" and rule_mod.RULE_ID.match(str(e.get("approved_by")))]
    if not approvals:
        return {"result": "pass", "detail": "no approval under a rule"}, [], {}
    rule_evs = [e for e in events if e.get("kind") == "rule"]
    samples = _sample_requests(ctx)
    registries, flags = {}, []
    for a in approvals:
        rid, aid, factory = a["approved_by"], a["id"], a.get("factory")
        when = records.parse_time(a["written_at"])
        action, ev = _rule_at(rule_evs, rid, when)
        if action not in ("added", "changed"):
            flags.append(_flag("rules", f"approval {aid} under {rid}, which wasn't in force at the time",
                               f"{a['path']}: " + (f"{rid} was {action} by {ev['id']}" if ev else
                                                   f"no rule event for {rid} before {a['written_at']}"), factory))
        else:
            try:
                expires = date.fromisoformat(str(rule_mod.read_rule(ctx.root, rid)[0].get("expires")))
            except (NsError, ValueError) as exc:
                expires, why = None, f"{exc}"
            if expires is None:
                flags.append(_flag("rules", f"approval {aid} under {rid}, whose expiry can't be read",
                                   f"{a['path']}: {why}", factory))
            elif when.astimezone(timezone.utc).date() > expires:
                flags.append(_flag("rules", f"approval {aid} under {rid} after the rule expired on {expires}",
                                   f"{a['path']}: written {a['written_at']}", factory))
        if a.get("sampled") is True and not samples.get(aid):
            flags.append(_flag("rules", f"sampled approval {aid} under {rid} has no request raised for it",
                               f"{a['path']}: no request in requests/ names {aid} in its evidence", factory))
        now_action, _ = _rule_at(rule_evs, rid, ctx.now)
        if now_action not in ("added", "changed"):
            continue  # already suspended or revoked: nothing left to suspend
        try:
            req = rule_mod._read_request(ctx, str(a.get("request")))
        except NsError as exc:
            flags.append(_flag("rules", f"approval {aid} under {rid}: its request can't be read",
                               f"{a['path']}: {exc}", factory))
            continue
        f, plan = req.get("factory") or factory, req.get("plan")
        if not f or not plan:
            flags.append(_flag("rules", f"approval {aid} under {rid}: its request names no factory and plan",
                               f"requests/{a.get('request')}.md", factory))
            continue
        if f not in registries:
            try:
                registries[f] = effective.effective(ctx.root, f)[0].get("effects") or {}
            except NsError:
                registries[f] = {}
        bad = _bad_outcomes(ctx, a, f, plan, events, registries[f], samples)
        if bad:
            flags.append(_flag("rules", f"{rid} is still active after a bad outcome on plan {plan} it approved: "
                               f"{'; '.join(bad)}. The orchestrator suspends it (rule suspend)",
                               f"approval {aid} ({a['path']}); rule event {_rule_at(rule_evs, rid, ctx.now)[1]['id']}", f))
    detail = f"{len(approvals)} approval(s) under a rule read"
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


def check_incidents(ctx, ns, since):
    """Open relay keys against each factory's incidents/ and intake/ (plan incidents, S14).

    With a relay block: a key open past GUARD that no lead took, and an incident still open after its key
    closed (or left the relay's 7 days). Always: an event intake item (not a deploy) past GUARD with no
    incident, and an incident with no intake item. With no relay block only the second pair runs, and the
    missing relay is no flag."""
    from . import flow
    root = Path(ctx.root)
    factories = _factories(ctx, ns)
    flags = []
    try:
        keys = relay_keys(ctx)
    except NsError as exc:
        keys = None
        flags.append(_flag("incidents", "couldn't read the relay's keys, so only incidents/ and intake/ were "
                           "compared", f"{getattr(exc, 'name', type(exc).__name__)}: {exc}"))
    per = {}
    for f in factories:
        fdir = root / "factories" / f
        intake = [i for i in flow._md_records(fdir / "intake") if i.get("kind") == "event" and i.get("incident_key")]
        opened = {str(i.get("id")): i for i in flow._md_records(fdir / "incidents")}
        taken = {}
        for st in flow._statuses(root, f):
            for entry in st.get("taken") or []:
                if isinstance(entry, dict) and entry.get("intake"):
                    taken.setdefault(entry["intake"], entry.get("decision"))
        per[f] = (intake, opened, taken)

    untaken = set()
    if keys is not None:
        by_id = {k.get("id"): k for k in keys if isinstance(k, dict)}
        for k in keys:
            if not isinstance(k, dict) or k.get("closed_at") or k.get("factory") not in per:
                continue
            f, kid = k["factory"], k.get("id")
            intake, opened, taken = per[f]
            items = [i for i in intake if i.get("incident_key") == kid]
            deploy = any((i.get("fields") or {}).get("kind") == "deploy" for i in items)
            done = {taken.get(i.get("id")) for i in items}
            if "taken" in done or (deploy and "rejected" in done) or kid in opened:
                continue
            at = flow._t(k.get("opened_at"))
            if at and ctx.now - at < GUARD:
                continue
            untaken.add((f, kid))
            where = (f"factories/{f}/intake/{items[0].get('id')}.md: no taken entry in the lead's status" if items
                     else "no intake item for it")
            flags.append(_flag("incidents", f"relay key {kid} has been open since {k.get('opened_at')} and no "
                               f"lead took it", where, f))
        for f, (intake, opened, taken) in per.items():
            for kid, i in opened.items():
                if i.get("state") != "open":
                    continue
                k = by_id.get(kid)
                if k is None or k.get("closed_at"):
                    why = (f"closed {k.get('closed_at')} ({k.get('closed_by')})" if k is not None
                           else "is no longer in the relay's keys")
                    flags.append(_flag("incidents", f"incident {kid} is still open, but its relay key {why}",
                                       f"factories/{f}/incidents/{records.incident_file_name(kid)}.md", f))
    n_intake = n_inc = 0
    for f, (intake, opened, taken) in per.items():
        n_inc += len(opened)
        ids_ = {str(i.get("id")) for i in intake}
        for i in intake:
            n_intake += 1
            kid = i.get("incident_key")
            if (i.get("fields") or {}).get("kind") == "deploy" or kid in opened or (f, kid) in untaken:
                continue
            if taken.get(i.get("id")) == "rejected":
                continue
            at = flow._t(i.get("triaged_at") or i.get("received_at"))
            if at and ctx.now - at < GUARD:
                continue
            flags.append(_flag("incidents", f"event intake {i.get('id')} (key {kid}) has no incident",
                               f"factories/{f}/intake/{i.get('id')}.md; no factories/{f}/incidents/"
                               f"{records.incident_file_name(str(kid))}.md", f))
        for kid, o in opened.items():
            if str(o.get("intake")) not in ids_:
                flags.append(_flag("incidents", f"incident {kid} names intake {o.get('intake')}, which isn't an "
                                   f"event intake item of {f}",
                                   f"factories/{f}/incidents/{records.incident_file_name(kid)}.md", f))
    detail = f"{n_inc} incident(s), {n_intake} event intake item(s) compared"
    detail += f", {len(keys)} relay key(s) read" if keys is not None else "; no relay block, so no keys read"
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


HOST_CHANGES = {"rollback": ("rollback_previous", "to_deploy"), "promote": ("promote", "deploy")}


def _host_targets(ctx, ns) -> list[tuple[str, str]]:
    """(factory, target) for each site target of a factory that has a host tool."""
    out = []
    for f in _factories(ctx, ns):
        try:
            r = rules(ctx, f)
        except (ImportError, NsError):
            continue
        if not any(isinstance(t, dict) and t.get("role") == "host" for t in (r.get("tools") or {}).values()):
            continue
        out += [(f, t["name"]) for t in r.get("targets") or []
                if isinstance(t, dict) and t.get("kind") == "site" and t.get("name")]
    return out


def _host_changes_recorded(root) -> set:
    """(effect type, deploy) for each rollback or promote recorded done (or done by the owner)."""
    evs = ledger.events(root)
    intents = {e.get("id"): e for e in evs if e.get("kind") == "intent"}
    out = set()
    for e in evs:
        if e.get("kind") not in ("done", "done-by-owner"):
            continue
        for kind, (effect_type, field) in HOST_CHANGES.items():
            if e.get("effect_type") == effect_type:
                key = (intents.get(e.get("effect_id")) or {}).get("key_fields") or {}
                if key.get(field):
                    out.add((kind, str(key[field])))
    return out


def check_deploys(ctx, ns, since):
    """The host's deploys against the ledger (plan host v1, S15): a production deploy that went live (or
    was built and held) whose commit no merge event explains, or a rollback or promote the host made
    with no rollback_previous or promote event, is a flag. Read through the relay's deploys route."""
    from . import relay
    try:
        relay.block(ctx.root)
    except NotFound:
        return {"result": "skipped", "detail": "no relay block, so the host's deploys can't be read"}, [], {}
    pairs = _host_targets(ctx, ns)
    if not pairs:
        return {"result": "skipped", "detail": "no factory has a host tool and a site target"}, [], {}
    shas = explained_shas(ctx.root)
    changes_ = _host_changes_recorded(ctx.root)
    flags, read, n = [], [], 0
    for f, t in pairs:
        query = "?" + urllib.parse.urlencode({"target": t, **({"since": since} if since else {})})
        try:
            answer = relay.call(ctx, "deploys", query)["answer"]
        except NsError as exc:
            flags.append(_flag("deploys", f"couldn't read the host's deploys of {t}",
                               f"{getattr(exc, 'name', type(exc).__name__)}: {exc}", f))
            continue
        read.append(t)
        for d in answer.get("deploys") or []:
            if not isinstance(d, dict) or not d.get("production") or d.get("state") != "success":
                continue
            n += 1
            if _known(str(d.get("commit") or ""), shas) or ("rollback", str(d.get("deploy"))) in changes_ \
                    or ("promote", str(d.get("deploy"))) in changes_:
                continue
            flags.append(_flag("deploys", f"deploy {d.get('deploy')} of {t} has no merge or rollback event",
                               f"commit {d.get('commit')}, deployed {d.get('at')}", f))
        for c in answer.get("changes") or []:
            if not isinstance(c, dict) or c.get("kind") not in HOST_CHANGES:
                continue
            if since and c.get("at") and str(c["at"]) < since:
                continue
            n += 1
            if (c["kind"], str(c.get("live"))) not in changes_:
                flags.append(_flag("deploys", f"a {c['kind']} of {t} to {c.get('live')} has no "
                                   f"{HOST_CHANGES[c['kind']][0]} event", f"from {c.get('from')}", f))
    detail = f"compared {n} deploy(s) and change(s) of {', '.join(read) or 'no target'} with the ledger"
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {}


RUNNERS = {
    "commits": check_commits,
    "approvals": check_approvals,
    "records": check_records,
    "checkpoints": check_checkpoints,
    "schedules": check_schedules,
    "task-actors": check_task_actors,
    "announcements": check_announcements,
    "end-condition": check_end_condition,
    "stale-docs": check_stale_docs,
    "handovers": check_handovers,
    "tool-grants": check_tool_grants,
    "plans-store": check_plans_store,
    "cleanups": check_cleanups,
    "rules": check_rules,
    "incidents": check_incidents,
    "task-stores": check_task_stores,
    "deploys": check_deploys,
}


def run_checks(ctx, only=None, since=None, confirmed=()):
    """(checks, flags, extra): every core check, or those in ``only``."""
    names = list(only or CHECKS)
    for name in names:
        if name not in RUNNERS:
            raise UsageError(f"unknown check {name!r}; checks: {', '.join(CHECKS)}")
    ns = nightshift(ctx)
    checks, flags, extra = [], [], {}
    for name in names:
        try:
            if name == "approvals":
                entry, fl, ex = check_approvals(ctx, ns, since, confirmed)
            else:
                entry, fl, ex = RUNNERS[name](ctx, ns, since)
        except Exception as exc:  # any failure, ours or a malformed adapter answer, is a flag, never a lost run
            why = f"{getattr(exc, 'name', type(exc).__name__)}: {exc}"
            entry, fl, ex = {"result": "error", "detail": why}, [_flag(name, f"the {name} check couldn't run", why)], {}
        checks.append({"check": name, **entry})
        flags += fl
        extra.update(ex)
    return checks, flags, extra


# --------------------------------------------------------------------------
# Streaks of verified runs per factory and action, and the auto proposals (nslib.auto)
# --------------------------------------------------------------------------

def _rules_or_none(ctx, factory):
    """The factory's rules in force, or None for one the config can't read (an ended factory)."""
    try:
        return rules(ctx, factory)
    except (ImportError, NsError):
        return None


def _days(ctx):
    from . import auto
    return lambda f: auto.settings(_rules_or_none(ctx, f) or {})["days"]


def counts_per_action(ctx) -> dict:
    """``counts_per_action`` for the report: each factory's streak per action (docs/formats.md)."""
    from . import auto
    return auto.counts(ctx, _days(ctx))


def auto_proposals(ctx) -> tuple[dict, list]:
    """(counts_per_action, auto_proposals): one propose-auto request per streak at auto_after.

    Only proposes: the request goes to the orchestrator, who raises it to the owner as a change
    card. Nothing here changes rules or writes a change file."""
    from . import auto
    known = {}

    def rules_of(f):
        if f not in known:
            known[f] = _rules_or_none(ctx, f)
        return known[f] or {}

    found = auto.streaks(ctx, lambda f: auto.settings(rules_of(f))["days"])
    live = {k: v for k, v in found.items() if known.get(k[0]) is not None}  # an ended factory gets no proposal
    return ({f"{f}:{a}": s["runs"] for (f, a), s in found.items()}, auto.propose(ctx, rules_of, live))


def work_proposals(ctx) -> tuple[list, list]:
    """(proposals, flags): the week's work proposals as intake items (nslib.proposals).

    The code host is reached only through the ``adapter`` seam; each factory's settings in force
    come from ``rules``. An ended factory (rules unreadable) gets none."""
    from . import proposals
    ns = nightshift(ctx)
    repos, _ = code_repos(ctx, ns)
    known = {f: _rules_or_none(ctx, f) for f in _factories(ctx, ns)}

    def call_of(factory):
        return adapter(ctx, "code_host", factory)[1]

    return proposals.run(ctx, ns, [f for f, r in known.items() if r is not None],
                         lambda f: [r for r in repos if r["factory"] == f], call_of, lambda f: known.get(f))


# --------------------------------------------------------------------------
# steward run: the report, the requests and the index
# --------------------------------------------------------------------------

def _need_steward(ctx):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "steward":
        raise Refused(f"only the steward runs {ctx.command or 'this'}")


def _guard(ctx):
    """Refuse a run that starts within 30 minutes of the last start; then mark this start."""
    p = Path(ctx.root) / "steward" / STARTED
    if p.is_file():
        try:
            last = records.parse_time(p.read_text(encoding="utf-8").strip())
        except UsageError:
            last = None
        if last is not None and ctx.now - last < GUARD:
            raise Refused(f"a steward run started at {records.now_iso(SimpleNamespace(now=last))}, "
                          f"less than 30 minutes ago")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".started.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(records.now_iso(ctx) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _topic(flag) -> str:
    """The same finding on a later run joins its open request instead of asking again."""
    key = f"{flag.get('factory') or ''}:{flag['what']}"
    return f"steward-{flag['check']}-{hashing.digest(key)[:8]}"


def _open_topics(ctx) -> dict:
    """topic -> request id, for the steward's requests nobody has closed yet."""
    base = Path(ctx.root) / "requests"
    closed = {e.get("request") for e in ledger.events(ctx.root, kind=CLOSED)}
    out = {}
    for p in sorted(base.glob("*.md")) if base.is_dir() else []:
        try:
            fields, _ = records.read(p)
        except NsError:
            continue
        if fields.get("role") == ctx.role and fields.get("topic") and fields.get("id") not in closed:
            out[fields["topic"]] = fields["id"]
    return out


REQUESTS_PER_RUN = 5  # the default for the most new requests one run files


def requests_per_run(ns) -> int:
    """nightshift.yaml's ``steward_requests_per_run``, else 5. Lowering it is a tightening; raising it is a
    loosening the owner approves as a change (``x-merge: down``, docs/config.md)."""
    value = ns.get("steward_requests_per_run")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return REQUESTS_PER_RUN


def _source_key(source):
    """``message:<id>``, ``tap:<id>`` or ``card:<id>`` for a flag about an owner's word, else None."""
    try:
        src = ledger.parse_source(source)
    except UsageError:
        return None
    return f"{src['kind']}:{src['id']}" if src["kind"] in ("tap", "card", "message") else None


def _groups(flags) -> list:
    """Flags in request groups, in order: flags of one check about one source (one message, tap or card)
    make one group; any other flag is a group of its own, keyed by its topic as before."""
    groups = {}
    for fl in flags:
        src = fl.get("_source")
        if src:
            key = f"{fl.get('factory') or ''}:source:{src}"
            topic = f"steward-{fl['check']}-{hashing.digest(key)[:8]}"
        else:
            topic = _topic(fl)
        groups.setdefault(topic, {"topic": topic, "source": src, "flags": []})["flags"].append(fl)
    return list(groups.values())


SUMMARY_TOPIC = "steward-more"  # the one summary request: a later run joins the open one (release-fixes T2)


def plan_requests(ctx, flags, cap) -> dict:
    """What raise_requests would do, read-only: ``joins`` (groups whose topic has an open request), ``filed``
    (at most ``cap`` new ones), ``over`` (the rest, which share the one summary request), ``summary`` (the
    open summary request, which ``over`` joins, else None), ``summary_done`` (the open summary request when
    nothing is over the cap, for the orchestrator to withdraw, else None) and ``count``, the requests a run
    files."""
    open_ = _open_topics(ctx)
    joins, new = [], []
    for g in _groups(flags):
        if g["topic"] in open_:
            joins.append({**g, "request": open_[g["topic"]]})
        else:
            new.append(g)
    filed, over = new[:cap], new[cap:]
    summary = open_.get(SUMMARY_TOPIC)
    return {"joins": joins, "filed": filed, "over": over, "summary": summary,
            "summary_done": summary if not over else None,
            "count": len(filed) + (1 if over and summary is None else 0)}


def summary_flags(ctx) -> list:
    """A flag when the summary request the last report named in ``summary_done`` is still open: the
    orchestrator withdraws a request named there (roles/orchestrator.md)."""
    done = (records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}).get("summary_done")
    if not done or done not in _open_topics(ctx).values():
        return []
    return [_flag("summary", "a summary request the last report marked summary_done is still open",
                  f"request {done}; the orchestrator withdraws it")]


def _request_fields(g) -> dict:
    flags = g["flags"]
    first = flags[0]
    if len(flags) == 1:
        evidence = first.get("evidence")
        question = first["what"] + (f" (evidence: {evidence})" if evidence else "")
    else:
        events = [f.get("_event") for f in flags if f.get("_event")]
        question = (f"{len(flags)} {first['check']} flags cite one source, {g['source']}: {first['what']}, and "
                    f"{len(flags) - 1} more like it. Events: {', '.join(events)}")
    return {
        "short": f"Steward: {first['check']}"[:40],
        "kind": "ask-orchestrator",
        "factory": first.get("factory"),
        "topic": g["topic"],
        "question": question,
        "why": "The steward's daily check found something the ledger, the config or the records don't explain.",
        "urgency": "today",
        "deadline": None,
        "safe_default": "none",
        "blocks": [],
    }


def raise_requests(ctx, flags, cap=None, report=None) -> int:
    """Give each flag a request to the orchestrator; a flag already open keeps its request. Flags about one
    source share one request. At most ``cap`` new requests (steward_requests_per_run); the rest share one
    summary request, filed once and joined by later runs while it is open, that points to the steward's
    newest report, which lists every flag. Returns the requests filed."""
    cap = requests_per_run(nightshift(ctx)) if cap is None else cap
    plan = plan_requests(ctx, flags, cap)
    for g in plan["joins"]:
        for fl in g["flags"]:
            fl["request"] = g["request"]
    for g in plan["filed"]:
        rid = records.write_record(ctx, "request", _request_fields(g))["id"]
        for fl in g["flags"]:
            fl["request"] = rid
    if plan["over"]:
        rid = plan["summary"]
        if rid is None:
            # No count and no run's own path: the file is never edited, and later runs join it.
            fields = {
                "short": "Steward: more flags in the report",
                "kind": "ask-orchestrator",
                "factory": None,
                "topic": SUMMARY_TOPIC,
                "question": ("More flags are waiting than the new requests a run files (steward_requests_per_run). "
                             "The steward's newest report lists them all, with their count: steward/latest.json."),
                "why": "The steward files at most a few new requests a run, so the rest wait in one summary.",
                "urgency": "today",
                "deadline": None,
                "safe_default": "none",
                "blocks": [],
            }
            rid = records.write_record(ctx, "request", fields)["id"]
        for g in plan["over"]:
            for fl in g["flags"]:
                fl["request"] = rid
    return plan["count"]


def follow(ctx, prev, named) -> tuple[list, list, list, list]:
    """(followed, settled, back, flags) for last run's ``followed`` entries, by their requests' ledger events.

    ``prev`` is last run's ``followed``; ``named`` the event ids a flag names this run, which the caller
    follows through that flag's request instead. For each other entry, the request's closing event decides:
    the owner's ``answer`` settles it (listed once, with the answer's id, then dropped); ``withdrawn`` with
    reason ``joins <id>`` moves it to the joined request, which decides in turn; ``expired`` or any other
    withdrawal puts it back in ``to_confirm`` with a flag; no closing event carries it. Silence never
    settles one (decision D2).
    """
    closing = {}
    for e in ledger.events(ctx.root, kind=CLOSED):
        if e.get("request"):
            closing[e["request"]] = e
    sources = None
    followed, settled, back, flags = [], [], [], []
    for entry in prev:
        if not isinstance(entry, dict) or not entry.get("event") or entry["event"] in named:
            continue
        eid, req, seen = entry["event"], entry.get("request"), set()
        e = closing.get(req)
        while e is not None and e["kind"] == "withdrawn" and str(e.get("reason") or "").startswith("joins ") \
                and req not in seen:
            seen.add(req)
            req = str(e["reason"])[len("joins "):].strip()
            e = closing.get(req)
        if e is None or (e["kind"] == "withdrawn" and req in seen):
            followed.append({"event": eid, "request": req})
        elif e["kind"] == "answer":
            settled.append({"event": eid, "request": req, "answer": e["id"]})
        else:
            if sources is None:
                sources = {x.get("id"): x for x in ledger.events(ctx.root, kind=("approval", "answer"))}
            src = sources.get(eid) or {}
            # The same entry check_approvals makes, so it is confirmed and carried like any other.
            item = {"event": eid, "source": src.get("source") or "unknown", "path": src.get("path") or "unknown"}
            if src.get("option"):
                item["option"] = src["option"]
            back.append(item)
            fl = _flag("approvals", f"approval {eid} was never settled",
                       f"request {req} {e['kind']}" + (f" ({e['reason']})" if e.get("reason") else ""),
                       src.get("factory"))
            fl.update({"_source": _source_key(src.get("source")), "_event": eid})
            flags.append(fl)
    return followed, settled, back, flags


def _body(checks, flags, to_confirm, confirmed=(), on_record=(), followed=(), settled=()) -> str:
    lines = ["## Checks", ""]
    lines += [f"- {c['check']}: {c['result']}" + (f" ({c['detail']})" if c.get("detail") else "") for c in checks]
    lines += ["", "## Flags", ""]
    lines += [f"- {f['check']}: {f['what']} (request {f.get('request')})" for f in flags] or ["- none"]
    if to_confirm:
        lines += ["", "## Approval sources left to confirm", ""]
        lines += [f"- {t['event']}: {t['source']}" for t in to_confirm]
    if confirmed:
        lines += ["", "## Approval sources confirmed", ""]
        lines += [f"- {c}" for c in confirmed]
    if on_record:
        lines += ["", "## Approval sources confirmed on record", "",
                  "The card lists the recorded option; the tap itself is the orchestrator's word.", ""]
        lines += [f"- {c}" for c in on_record]
    if followed:
        lines += ["", "## Approvals followed through a request", "",
                  "Flagged; settled only by the owner's answer to the request.", ""]
        lines += [f"- {f['event']}: request {f['request']}" for f in followed]
    if settled:
        lines += ["", "## Approvals settled", ""]
        lines += [f"- {x['event']}: request {x['request']}, answer {x['answer']}" for x in settled]
    return "\n".join(lines) + "\n"


def load_own(path, root) -> dict:
    """The steward's own findings for ``steward run --from``: flags, checks, confirmed (approval ids only),
    confirmed_on_record, and taps (tap message id -> what the steward read of it)."""
    if not path:
        return {}
    fields, _ = records.load_input(path, None)
    out = {"flags": [], "checks": [], **{k: _event_ids(fields, k) for k in ("confirmed", "confirmed_on_record")}}
    wrong = [e for e, k in ledger.kinds_of(root, out["confirmed"]).items() if k != "approval"]
    if wrong:
        raise UsageError(f"confirmed lists only approval events; not one: {', '.join(wrong)}")
    out["taps"] = _tap_readings(fields.get("taps") or [])
    for f in fields.get("flags") or []:
        if not isinstance(f, dict) or not f.get("check") or not f.get("what"):
            raise UsageError("each flag in --from needs check and what")
        records.check_name(f["check"], "check")
        fl = _flag(f["check"], str(f["what"]), f.get("evidence"), f.get("factory"))
        if f.get("events") is not None:
            fl["events"] = _event_ids(f, "events")
            wrong = [e for e, k in ledger.kinds_of(root, fl["events"]).items() if k not in ("approval", "answer")]
            if wrong:
                raise UsageError(f"a flag's events are approval or answer events; not one: {', '.join(wrong)}")
        out["flags"].append(fl)
    for c in fields.get("checks") or []:
        if not isinstance(c, dict) or not c.get("check") or c.get("result") not in ("pass", "flag", "skipped", "error"):
            raise UsageError("each check in --from needs check and a result of pass, flag, skipped or error")
        records.check_name(c["check"], "check")
        out["checks"].append({k: c[k] for k in ("check", "result", "detail") if k in c})
    return out


TAP_RESULTS = ("read", "missing", "unreadable")


def _tap_readings(value) -> dict:
    """``taps`` from the findings file, by tap id. Each has ``tap`` and a ``result``; one that was ``read``
    also has ``by_owner``, ``decision_id``, ``question``, ``option`` and ``approves`` (roles/steward.md, step
    1). A field left out exits 2, so nothing is confirmed on a reading that doesn't say it was checked."""
    if not isinstance(value, list) or not all(isinstance(t, dict) for t in value):
        raise UsageError("taps in --from is a list of readings, each with tap and result")
    out = {}
    for t in value:
        tap = t.get("tap")
        if not isinstance(tap, str) or not tap.strip() or tap in out:
            raise UsageError(f"each reading in taps names its own tap, by message id; got {tap!r}")
        if t.get("result") not in TAP_RESULTS:
            raise UsageError(f"tap {tap}: result is one of {', '.join(TAP_RESULTS)}")
        if t["result"] == "read":
            bad = [k for k in ("by_owner", "approves") if not isinstance(t.get(k), bool)]
            bad += [k for k in ("decision_id", "question", "option")
                    if not isinstance(t.get(k), str) or not t[k].strip()]
            if bad:
                raise UsageError(f"tap {tap} was read, so it needs {', '.join(bad)}")
        out[tap] = t
    return out


def _event_ids(fields: dict, key: str) -> list:
    """``confirmed``, ``confirmed_on_record`` or a flag's ``events`` from the findings file: a list of event ids."""
    value = fields.get(key) or []
    if not isinstance(value, list):
        raise UsageError(f"{key} in --from is a list of event ids")
    for v in value:
        records.check_id(v, f"{key} event id")
    return list(value)


def _check_lists(ctx, confirmed, on_record) -> None:
    """Keep the two lists apart (acceptance check 1 of core-follow-ups-4): a card-sourced event with a
    recorded ``option`` can't be confirmed from its source, since the tap can't be read, so it belongs in
    ``confirmed_on_record``; and only such an event may be there. A tap-sourced one goes in neither: the
    script confirms it from the reading under ``taps``. Anything else exits 2."""
    evs = {e.get("id"): e for e in ledger.events(ctx.root, kind=("approval", "answer"))}

    def on_card(e):
        return (_source_key(e.get("source")) or "").startswith("card:") and bool(e.get("option"))
    for eid in confirmed:
        if eid in evs and (_source_key(evs[eid].get("source")) or "").startswith("tap:"):
            raise UsageError(f"{eid} cites a tap: list what you read of it under taps, not confirmed")
        if eid in evs and on_card(evs[eid]):
            raise UsageError(f"{eid} rests on a recorded card option: list it under confirmed_on_record, "
                             "not confirmed")
    for eid in on_record:
        if eid not in evs or not on_card(evs[eid]):
            raise UsageError(f"confirmed_on_record holds only approvals and answers with a card source and "
                             f"an option; {eid} isn't one")


def carry_unconfirmed(ctx, to_confirm, confirmed, flags) -> list:
    """Approvals left to confirm on the last run stay listed until confirmed; still open now is a flag.

    ``since`` moves to each run's time, so without this an approval the steward
    didn't confirm would never be looked at again.
    """
    prev = (records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}).get("to_confirm") or []
    now_ids = {t.get("event") for t in to_confirm}
    out = list(to_confirm)
    for t in prev:
        if not isinstance(t, dict) or t.get("event") in confirmed:
            continue
        if t.get("event") not in now_ids:
            out.append(t)
            now_ids.add(t.get("event"))
        fl = _flag("approvals", f"approval {t.get('event')} still unconfirmed after a second run",
                   f"{t.get('path')}: {t.get('source')}")
        fl.update({"_source": _source_key(t.get("source")), "_event": t.get("event")})
        flags.append(fl)
    return out


def gather(ctx, since, own, only=None) -> dict:
    """The run's checks and flags, read-only: the core checks (or those in ``only``), the steward's own
    findings, and, with the approvals check, last run's followed and still-unconfirmed approvals. Both
    ``steward check`` and ``steward run`` use it, so the dry run sees the flags the run raises."""
    confirmed = list(own.get("confirmed") or [])
    on_record = list(own.get("confirmed_on_record") or [])
    _check_lists(ctx, confirmed, on_record)
    own_flags = [{k: v for k, v in fl.items() if k != "standing"} for fl in own.get("flags") or []]
    named = {ev for fl in own_flags for ev in fl.get("events") or []}
    tapped, failed, unread = judge_taps(ctx, since, own.get("taps"), named)
    confirmed += tapped
    own_flags += failed
    checks, flags, extra = run_checks(ctx, only, since=since, confirmed=confirmed + on_record)
    if failed or unread:
        for c in checks:
            if c["check"] == "approvals" and c["result"] == "pass":
                c["result"] = "flag"
    checks += own.get("checks") or []
    flags += own_flags + unread
    if only is None:
        flags += summary_flags(ctx)
    fresh = list(extra.get("to_confirm") or [])
    followed, settled, to_confirm = [], [], fresh
    if only is None or "approvals" in only:
        # Events a flag names leave to_confirm and are followed through the flag's request (D2).
        named = [ev for fl in own_flags for ev in fl.get("events") or []]
        prev = (records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}).get("followed") or []
        followed, settled, back, unsettled = follow(ctx, prev, set(named))
        flags += unsettled
        skip = set(named) | {f["event"] for f in followed}
        fresh = [t for t in fresh if t.get("event") not in skip] + back
        to_confirm = carry_unconfirmed(ctx, fresh, confirmed + on_record + sorted(skip), flags)
    return {"checks": checks, "flags": flags, "own_flags": own_flags, "to_confirm": to_confirm,
            "followed": followed, "settled": settled, "confirmed": confirmed, "on_record": on_record}


STANDING_KEYS = ("check", "what", "factory", "evidence")


def split_standing(ctx, flags: list) -> tuple[list, list]:
    """(flags, standing): a standing flag is one the owner can't act on, such as a code host that
    can't search a factory's base branch (``standing: True``). It files no request. It is listed in the
    report's ``standing``, with ``new: true`` on the run where it first appears or changes (another
    factory, another reason), so the daily report shows it once, on its Health line; while it stays
    the same it is kept in the steward's report only and the daily report stays quiet."""
    prev = (records.read_json(Path(ctx.root) / "steward" / "latest.json", None) or {}).get("standing") or []
    seen = {tuple(x.get(k) for k in STANDING_KEYS) for x in prev if isinstance(x, dict)}
    raise_, standing = [], []
    for fl in flags:
        if not fl.get("standing"):
            raise_.append(fl)
            continue
        kept = {k: fl[k] for k in STANDING_KEYS if k in fl}
        kept["new"] = tuple(kept.get(k) for k in STANDING_KEYS) not in seen
        standing.append(kept)
    return raise_, standing


def run(ctx, since=None, own=None) -> dict:
    _need_steward(ctx)
    own = own or {}
    _guard(ctx)
    since = since or last_run_at(ctx)
    confirm_stores(ctx)
    g = gather(ctx, since, own)
    checks, flags, own_flags, to_confirm = g["checks"], g["flags"], g["own_flags"], g["to_confirm"]
    followed, settled, confirmed, on_record = g["followed"], g["settled"], g["confirmed"], g["on_record"]
    from . import audit
    audit_out = audit.build(ctx)
    counts, proposed = auto_proposals(ctx)
    filed, more = work_proposals(ctx)
    flags, standing = split_standing(ctx, flags)
    more, more_standing = split_standing(ctx, more)
    standing += more_standing
    cap = requests_per_run(nightshift(ctx))
    # What steward check counts: the requests for these flags alone, before the proposals' own flags,
    # which come after them, so they take only places the checks left free.
    checks_only = plan_requests(ctx, flags, cap)["count"]
    flags += more
    report = records.rel(ctx, records.record_path("steward-report", {}, ctx, None))
    plan = plan_requests(ctx, flags, cap)  # what the run does, read before it files anything
    requested = raise_requests(ctx, flags, cap, report)
    for fl in own_flags:
        for ev in fl.get("events") or []:
            if ev not in {f["event"] for f in followed}:
                followed.append({"event": ev, "request": fl["request"]})
    fields = {
        "run_at": records.now_iso(ctx),
        "since": since,
        "checks": checks,
        "flags": [{k: f[k] for k in ("check", "what", "factory", "request", "evidence") if k in f} for f in flags],
        "to_confirm": to_confirm,
        "confirmed": confirmed,
        "confirmed_on_record": on_record,
        "followed": followed,
        "settled": settled,
        "proposals": filed,
        "counts_per_action": counts,
        "auto_proposals": proposed,
        "standing": standing,
        "summary_done": plan["summary_done"],
    }
    out = records.write_record(ctx, "steward-report", fields, _body(checks, flags, to_confirm, confirmed, on_record,
                                                                   followed, settled))
    from . import index, lessons
    idx = index.build(ctx)
    # Doc edits are drafted in the daily run, before the daily report (learning T3).
    drafts = lessons.draft(ctx)
    return {"report": out["path"], "requests": requested, "requests_without_proposals": checks_only, "flags": fields["flags"], "to_confirm": to_confirm,
            "followed": followed,
            "settled": settled, "index": idx["path"],
            "audit": audit_out, "proposals": filed, "auto_proposals": proposed, "lessons": drafts,
            "standing": standing,
            "summary": next((g["flags"][0].get("request") for g in plan["over"]), None),
            "summary_done": plan["summary_done"]}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def cli(argv, ctx) -> dict:
    if not argv or argv[0] not in ("check", "run"):
        raise UsageError("usage: steward check [--only NAME,...] [--since ISO] | steward run [--since ISO] [--from FILE]")
    sub = argv[0]
    p = _Parser(prog=f"steward {sub}", add_help=False)
    p.add_argument("--since")
    if sub == "check":
        p.add_argument("--only")
    else:
        p.add_argument("--from", dest="from_")
    a, extra = p.parse_known_args(argv[1:])
    if extra:
        raise UsageError(f"steward {sub}: unknown arguments: {' '.join(extra)}")
    if a.since:
        records.parse_time(a.since)
    if sub == "run":
        # A run that wrote its report succeeded: its flags are already requests to the orchestrator.
        return run(ctx, a.since, load_own(a.from_, ctx.root))
    only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
    g = gather(ctx, a.since or last_run_at(ctx), {}, only)
    raised, standing = split_standing(ctx, g["flags"])
    flags = [{k: v for k, v in f.items() if not k.startswith("_")} for f in raised]
    plan = plan_requests(ctx, raised, requests_per_run(nightshift(ctx)))
    # The run also files work proposals, which this dry run leaves out: it would have to write them.
    result = {"checks": g["checks"], "flags": flags, "to_confirm": g["to_confirm"], "requests": plan["count"],
              "summary": plan["summary"] if plan["over"] else None, "summary_done": plan["summary_done"],
              "standing": standing, "requests_left_out": "work proposals: steward run files them, and any flags they raise"}
    if flags:
        from . import CheckFailed
        err = CheckFailed(f"{len(flags)} flag(s)")
        err.result = result
        raise err
    return result
