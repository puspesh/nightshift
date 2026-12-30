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
  host; a card or message source can only be read by the steward itself,
  so it is listed under ``to_confirm`` (roles/steward.md says how).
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

Every check reads only through records, the ledger and the adapters, and
names service roles, never providers, so it works the same for any factory.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets as _secrets
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from . import NotEnabled, NotFound, NsError, Refused, UsageError, adapters, hashing, ledger, records

CHECKS = ("commits", "approvals", "records", "checkpoints", "schedules", "task-actors", "announcements",
          "end-condition")
MAX_RENEWALS = 2
GUARD = timedelta(minutes=30)
AUTO_WINDOW = timedelta(days=30)
CHECK_KINDS = ("verified", "failed", "unverifiable", "pending-check")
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

    def call(argv):
        if not adapters.has_operation(man, argv[0].replace("-", "_")):
            raise NotEnabled(f"{role} adapter {name} has no {argv[0].replace('-', '_')} operation")
        return module.cli(list(argv), actx)

    return man, call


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
        elif src["kind"] in ("card", "message"):
            if eid not in confirmed:
                to_confirm.append({"event": eid, "source": e.get("source"), "path": e["path"]})
        else:
            flags.append(_flag("approvals", f"approval {eid} cites a {src['kind']} source, not the owner's word",
                               f"{e['path']}: {e.get('source')}", factory))
    detail = f"{len(evs)} approval(s) re-checked"
    if to_confirm:
        detail += f"; {len(to_confirm)} to confirm by reading the source"
    return {"result": "flag" if flags else "pass", "detail": detail}, flags, {"to_confirm": to_confirm}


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
            for t in tasks:
                n += 1
                hist = call(["get", t["id"], "--factory", f]).get("history") or []
                for h in hist:
                    if since_t and h.get("at") and records.parse_time(h["at"]) < since_t:
                        continue
                    if h.get("actor") not in leads:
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


RUNNERS = {
    "commits": check_commits,
    "approvals": check_approvals,
    "records": check_records,
    "checkpoints": check_checkpoints,
    "schedules": check_schedules,
    "task-actors": check_task_actors,
    "announcements": check_announcements,
    "end-condition": check_end_condition,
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
# Counting verified runs per action (for the move-to-auto proposal, stage 2)
# --------------------------------------------------------------------------

def counts_per_action(ctx) -> dict:
    """Verified effects in a row per effect type, newest first, within 30 days.

    A failed or unverifiable check ends the run of an effect type; effects
    not checked yet, or still pending, are passed over.
    """
    cutoff = ctx.now - AUTO_WINDOW
    intents, latest = {}, {}
    for e in ledger.events(ctx.root, kind=("intent",) + CHECK_KINDS):
        if e.get("kind") == "intent":
            intents[e.get("effect_id") or e.get("id")] = e
        else:
            latest[e.get("effect_id")] = e.get("kind")
    counts, stopped = {}, set()
    for eid, e in sorted(intents.items(), key=lambda kv: str(kv[1].get("written_at")), reverse=True):
        t = e.get("effect_type")
        if not t:
            continue
        counts.setdefault(t, 0)
        if t in stopped:
            continue
        when = e.get("written_at")
        if when and records.parse_time(when) < cutoff:
            stopped.add(t)
            continue
        result = latest.get(eid)
        if result == "verified":
            counts[t] += 1
        elif result in ("failed", "unverifiable"):
            stopped.add(t)
    return counts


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


def raise_requests(ctx, flags) -> int:
    """Give each flag a request to the orchestrator; a flag already open keeps its request. Returns new ones."""
    open_ = _open_topics(ctx)
    new = 0
    for fl in flags:
        topic = _topic(fl)
        if topic in open_:
            fl["request"] = open_[topic]
            continue
        evidence = fl.get("evidence")
        fields = {
            "short": f"Steward: {fl['check']}"[:40],
            "kind": "ask-orchestrator",
            "factory": fl.get("factory"),
            "topic": topic,
            "question": fl["what"] + (f" (evidence: {evidence})" if evidence else ""),
            "why": "The steward's daily check found something the ledger, the config or the records don't explain.",
            "urgency": "today",
            "deadline": None,
            "safe_default": "none",
            "blocks": [],
        }
        out = records.write_record(ctx, "request", fields)
        fl["request"] = out["id"]
        open_[topic] = out["id"]
        new += 1
    return new


def _body(checks, flags, to_confirm, confirmed=()) -> str:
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
    return "\n".join(lines) + "\n"


def load_own(path) -> dict:
    """The steward's own findings for ``steward run --from``: flags, checks, confirmed."""
    if not path:
        return {}
    fields, _ = records.load_input(path, None)
    out = {"flags": [], "checks": [], "confirmed": list(fields.get("confirmed") or [])}
    for f in fields.get("flags") or []:
        if not isinstance(f, dict) or not f.get("check") or not f.get("what"):
            raise UsageError("each flag in --from needs check and what")
        records.check_name(f["check"], "check")
        out["flags"].append(_flag(f["check"], str(f["what"]), f.get("evidence"), f.get("factory")))
    for c in fields.get("checks") or []:
        if not isinstance(c, dict) or not c.get("check") or c.get("result") not in ("pass", "flag", "skipped", "error"):
            raise UsageError("each check in --from needs check and a result of pass, flag, skipped or error")
        records.check_name(c["check"], "check")
        out["checks"].append({k: c[k] for k in ("check", "result", "detail") if k in c})
    return out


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
        flags.append(_flag("approvals", f"approval {t.get('event')} still unconfirmed after a second run",
                           f"{t.get('path')}: {t.get('source')}"))
    return out


def run(ctx, since=None, own=None) -> dict:
    _need_steward(ctx)
    own = own or {}
    _guard(ctx)
    since = since or last_run_at(ctx)
    checks, flags, extra = run_checks(ctx, since=since, confirmed=own.get("confirmed") or ())
    checks += own.get("checks") or []
    flags += own.get("flags") or []
    confirmed = list(own.get("confirmed") or [])
    to_confirm = carry_unconfirmed(ctx, extra.get("to_confirm") or [], confirmed, flags)
    raise_requests(ctx, flags)
    fields = {
        "run_at": records.now_iso(ctx),
        "since": since,
        "checks": checks,
        "flags": [{k: f[k] for k in ("check", "what", "factory", "request", "evidence") if k in f} for f in flags],
        "to_confirm": to_confirm,
        "confirmed": confirmed,
        "proposals": [],
        "counts_per_action": counts_per_action(ctx),
    }
    out = records.write_record(ctx, "steward-report", fields, _body(checks, flags, to_confirm, confirmed))
    from . import index
    idx = index.build(ctx)
    return {"report": out["path"], "flags": fields["flags"], "to_confirm": to_confirm, "index": idx["path"]}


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
        return run(ctx, a.since, load_own(a.from_))
    only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
    checks, flags, extra = run_checks(ctx, only, a.since or last_run_at(ctx))
    result = {"checks": checks, "flags": flags, "to_confirm": extra.get("to_confirm", [])}
    if flags:
        from . import CheckFailed
        err = CheckFailed(f"{len(flags)} flag(s)")
        err.result = result
        raise err
    return result
