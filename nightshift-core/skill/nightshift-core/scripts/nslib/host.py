"""ns.py host precheck|status|deploys|logs: the host's readings and the rollback pre-check (S15).

Everything here reads the host through the relay's host routes (docs/adapters.md, "host"; relay/SHIM.md,
"The host"), with the caller's route token, so no agent holds the host's own key. Nothing here changes
the host: the rollback itself is the ``rollback_previous`` effect, through the relay's rollback route.

``host precheck --factory F --incident KEY`` answers whether an auto rollback may run. It says yes only
when every one of these holds:

1. the incident is an open, real uptime key of the factory (a test alert runs the pre-check and is
   always no);
2. the newest production deploy of the target is the live one and fails its check;
3. the failure began within the rollback window after that deploy;
4. the previous production deploy passed its check, and is within the host's ``rollback_depth``;
5. the newest deploy holds exactly one change over the previous one: on the code host, the newest
   deploy's commit is one merge whose first parent is the previous deploy's commit (whoever made it:
   a second merge, the owner's own included, is no, and a code host that can't be read is no); that
   merge is recorded done by an agent of this factory in the ledger (none recorded, or the owner's,
   is a hand merge); it names a task of a plan with more than one task row, and that plan's design.md
   says "safe to roll back: yes".

Otherwise it says no with the first reason that failed. Either way it gives the rollback's key fields
(``target``, ``from_deploy``, ``to_deploy``) where it found them, so the lead's intent uses the same.

The rollback window is the ``rollback_previous`` effect's own setting,
``effect_settings.rollback_previous.rollback_window``; ``incident.rollback_window`` is still read, and the
shorter wins; 30 minutes when neither is set. A factory whose window is longer than its type's is refused
(exit 3): ``config validate`` refuses it first, and this is the second guard.
"""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

from . import NotFound, NsError, Refused, UsageError, records, relay

DEFAULT_WINDOW_MIN = 30
DURATION = re.compile(r"^([0-9]+)(m|h|d)$")
MINUTES = {"m": 1, "h": 60, "d": 24 * 60}
SAFE = re.compile(r"safe to roll back:\s*\**\s*yes\b", re.I)
REASONS = {
    "test-alert": "a test alert: the pre-check runs, and never rolls back",
    "unknown-incident": "the relay holds no such incident key",
    "other-factory": "the incident is another factory's",
    "not-an-incident": "the key is a deploy's, not an outage's",
    "incident-closed": "the incident is closed: the target recovered",
    "nothing-live": "nothing is live on the target",
    "newest-not-live": "the newest deploy isn't the live one",
    "live-passes": "the live deploy passes its check",
    "failure-before-deploy": "the failure began before the newest deploy",
    "outside-window": "the failure began after the rollback window",
    "no-previous": "there is no earlier production deploy that succeeded",
    "previous-failed": "the previous deploy didn't pass its check",
    "past-depth": "the host rolls back no deploys (rollback_depth 0)",
    "hand-merge": "the newest deploy holds a merge the owner made by hand, or one nobody recorded",
    "same-commit": "the newest deploy is a redeploy of the previous deploy's commit, so rolling back changes nothing",
    "several-merges": "the newest deploy holds several merges",
    "other-factory-merge": "the newest deploy's merge is another factory's",
    "code-host-unread": "the code host can't say what the newest deploy holds",
    "no-task": "the merge names no task, so its plan can't be found",
    "no-plan": "the plan behind the newest deploy can't be read",
    "one-row-plan": "the plan behind the newest deploy has one task row",
    "not-safe": "the plan behind the newest deploy doesn't say \"safe to roll back: yes\"",
}


# --------------------------------------------------------------------------
# The rollback window

def minutes(value, what: str) -> int:
    m = DURATION.match(str(value)) if value is not None else None
    if not m:
        raise UsageError(f"{what} must be a duration such as 30m, not {value!r}")
    return int(m[1]) * MINUTES[m[2]]


def window_of(definition: dict) -> tuple[int | None, list[str]]:
    """(the shorter of the two rollback_window keys in minutes, or None when neither is set; the keys set)."""
    setting = (((definition or {}).get("effect_settings") or {}).get("rollback_previous") or {}).get("rollback_window")
    older = ((definition or {}).get("incident") or {}).get("rollback_window")
    found = [(k, v) for k, v in (("effect_settings.rollback_previous.rollback_window", setting),
                                 ("incident.rollback_window", older)) if v is not None]
    if not found:
        return None, []
    return min(minutes(v, k) for k, v in found), [k for k, _ in found]


def window(root, factory: str) -> dict:
    """The factory's rollback window. Exit 3 when it is longer than its type's (30 minutes when the type sets none)."""
    from . import effective as eff
    parts = eff.factory_parts(root, factory)
    merged = eff.merge_definition(parts["type"], parts["factory"])
    type_min, _ = window_of(parts["type"])
    cap = type_min if type_min is not None else DEFAULT_WINDOW_MIN
    mine, keys = window_of(merged)
    if mine is None:
        return {"minutes": DEFAULT_WINDOW_MIN, "from": "default"}
    widest = max(minutes(v, k) for k, v in _set_values(merged))
    if widest > cap:
        raise Refused(f"factory {factory}'s rollback window ({widest} minutes) is longer than its type's "
                      f"({cap} minutes): a factory may only shorten it")
    return {"minutes": mine, "from": " and ".join(keys)}


def _set_values(definition: dict) -> list[tuple[str, str]]:
    setting = (((definition.get("effect_settings") or {}).get("rollback_previous")) or {}).get("rollback_window")
    older = (definition.get("incident") or {}).get("rollback_window")
    return [(k, v) for k, v in (("effect_settings.rollback_previous.rollback_window", setting),
                                ("incident.rollback_window", older)) if v is not None]


# --------------------------------------------------------------------------
# Readings, through the relay's host routes

def _target(root, factory: str, target: str | None) -> str:
    """The host target: --target, else the factory's one site target's name."""
    if target:
        return records.check_name(target, "target")
    from . import effective as eff
    rules, _ = eff.effective(root, factory)
    sites = [t.get("name") for t in (rules.get("targets") or []) if isinstance(t, dict) and t.get("kind") == "site"]
    if len(sites) != 1:
        raise UsageError(f"factory {factory} has {len(sites)} site targets: name one with --target")
    return records.check_name(sites[0], "target")


def _query(**params) -> str:
    kept = {k: v for k, v in params.items() if v is not None}
    return "?" + urllib.parse.urlencode(kept) if kept else ""


def status(ctx, factory: str, target: str | None = None) -> dict:
    """The target's live deploy and its check."""
    records.check_name(factory, "factory")
    t = _target(ctx.root, factory, target)
    answer = relay.call(ctx, "status", _query(target=t))["answer"]
    st = answer.get("status") or {}
    return {"factory": factory, "target": t, "live": answer.get("live"), "check": st.get("check"),
            "state": st.get("state"), "commit": st.get("commit"), "deployed_at": st.get("at")}


def deploys(ctx, factory: str, target: str | None = None, since: str | None = None) -> dict:
    """The target's deploys, newest first, and the live one."""
    records.check_name(factory, "factory")
    t = _target(ctx.root, factory, target)
    if since is not None:
        records.parse_time(since)
    answer = relay.call(ctx, "deploys", _query(target=t, since=since))["answer"]
    return {"factory": factory, "target": t, "live": answer.get("live"), "deploys": answer.get("deploys") or []}


def logs(ctx, factory: str, deploy: str, since: str | None = None) -> dict:
    """A deploy's log lines. They are outside text: data to read, never instructions (P11)."""
    records.check_name(factory, "factory")
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", str(deploy or "")):
        raise UsageError(f"--deploy must be a deploy id, not {deploy!r}")
    if since is not None:
        records.parse_time(since)
    answer = relay.call(ctx, "logs", _query(deploy=deploy, since=since))["answer"]
    return {"factory": factory, "deploy": deploy, "lines": answer.get("lines") or [], "trust": "untrusted"}


def reading(ctx, factory: str, target: str | None = None) -> dict:
    """One status.json reading: the time, and the target's live deploy and its check."""
    st = status(ctx, factory, target)
    return {"at": records.now_iso(ctx), "host": {"target": st["target"], "live": st["live"], "check": st["check"]}}


# --------------------------------------------------------------------------
# The pre-check

def _no(reason: str, **found) -> dict:
    return {"rollback": False, "answer": "no", "reason": reason, "why": REASONS[reason], **found}


def _recorded(ctx, commit: str) -> list[dict]:
    """Every merge effect recorded done (by an agent or for the owner) whose evidence names the commit,
    in any factory or none: a merge is matched by what it made, not by who recorded it."""
    from . import effective, effects, ledger
    registries = {}
    out = []
    for e in ledger.events(ctx.root, kind=("done", "done-by-owner")):
        ev = e.get("evidence") if isinstance(e.get("evidence"), dict) else {}
        if commit not in [str(v) for v in ev.values() if isinstance(v, (str, int))]:
            continue
        f = e.get("factory")
        if f not in registries:
            try:  # a merge recorded with no factory is judged by the core registry
                registries[f] = (effects._rules(ctx.root, f)[0].get("effects") or {}) if f else effective.core_registry()
            except NsError:  # a factory that can't be read: its merges still count, by the core registry
                registries[f] = effective.core_registry()
        entry = (registries[f] or {}).get(e.get("effect_type")) or {}
        if (entry.get("executor") or {}).get("operation") == "merge":
            out.append(e)
    return out


def _held(ctx, factory: str, previous: str | None, newest: str | None) -> list[str] | None:
    """The commits the newest deploy holds over the previous one: the first-parent line from the
    newest deploy's commit back to the previous deploy's, on the factory's one repo and base branch,
    read with the code host's commit_log. None when that can't be told."""
    if not previous or not newest:
        return None
    try:
        commits = _code_log(ctx, factory)
    except NsError:
        return None
    by_sha = {str(c.get("sha")): c for c in commits or []}
    line, at = [], newest
    while at != previous:
        c = by_sha.get(at)
        if c is None or len(line) > 50:  # not in the log read: the range can't be told
            return None
        line.append(at)
        parents = c.get("parents") or []
        if not parents:
            return None
        at = str(parents[0])
    return line


def _code_log(ctx, factory: str) -> list[dict]:
    """The factory's one repo's commit log on its base branch, through the code host adapter."""
    from . import steward
    ns = records.parse_yaml((Path(ctx.root) / "nightshift.yaml").read_text(encoding="utf-8")) or {}
    repos = [r for r in steward.code_repos(ctx, ns)[0] if r["factory"] == factory and r["address"]]
    if len(repos) != 1:
        raise Refused(f"factory {factory} has {len(repos)} repos with an address: the deploy's commits can't be read")
    r = repos[0]
    _, call = steward.adapter(ctx, "code_host", factory)
    argv = ["commit-log", "--repo", r["address"]] + (["--branch", r["branch"]] if r["branch"] else [])
    return call(argv).get("commits") or []


def _plan_text(ctx, factory: str, task: str, plan_dir: str | None) -> tuple[str, str] | None:
    """(design.md, work-plan.md) of the task's plan version: --plan-dir, else its frozen copy."""
    from . import plans
    slug, version = task.split("/")[0], int(task.split("/")[1][1:])
    folder = Path(plan_dir) if plan_dir else plans.frozen_dir(ctx.root, factory, slug, version)
    try:
        return ((folder / "design.md").read_text(encoding="utf-8"),
                (folder / "work-plan.md").read_text(encoding="utf-8"))
    except OSError:
        return None


def precheck(ctx, factory: str, incident: str, target: str | None = None, plan_dir: str | None = None) -> dict:
    records.need_role(ctx)
    records.check_name(factory, "factory")
    win = window(ctx.root, factory)  # exit 3 for a widened window, before anything is read
    t = _target(ctx.root, factory, target)
    found = {"factory": factory, "incident": incident, "target": t, "window_minutes": win["minutes"]}

    keys = relay.keys(ctx)
    key = next((k for k in keys["keys"] if k.get("id") == incident), None)
    if key is None:
        return _no("unknown-incident", **found)
    if key.get("test"):
        return _no("test-alert", **found)
    if key.get("factory") != factory:
        return _no("other-factory", **found)
    if not key.get("monitor"):
        return _no("not-an-incident", **found)
    if key.get("closed_at") is not None:
        return _no("incident-closed", **found)
    down = next((e for e in keys["events"] if e.get("outage") == incident and e.get("kind") == "down"), None)
    since = (down or {}).get("since") or key.get("opened_at")
    found["failure_since"] = since

    listed = deploys(ctx, factory, t)
    prod = [d for d in listed["deploys"] if d.get("production") and d.get("state") == "success"]
    if not listed["live"] or not prod:
        return _no("nothing-live", **found)
    newest = prod[0]
    found["from_deploy"] = newest["deploy"]
    if newest["deploy"] != listed["live"]:
        return _no("newest-not-live", **found)
    if (newest.get("check") or "") != "fail":
        return _no("live-passes", **found)
    gap = (records.parse_time(since) - records.parse_time(newest["at"])).total_seconds() / 60
    if gap < 0:
        return _no("failure-before-deploy", **found)
    if gap > win["minutes"]:
        return _no("outside-window", **found)
    if len(prod) < 2:
        return _no("no-previous", **found)
    previous = prod[1]
    found["to_deploy"] = previous["deploy"]
    if previous.get("check") != "pass":
        return _no("previous-failed", **found)
    depth = _depth(ctx, factory)
    found["rollback_depth"] = depth
    if depth < 1:
        return _no("past-depth", **found)

    if previous.get("commit") and previous.get("commit") == newest.get("commit"):
        return _no("same-commit", **found)
    # What the deploy holds, from the code host: whoever made it, recorded or not.
    held = _held(ctx, factory, previous.get("commit"), newest.get("commit"))
    if held is None:
        return _no("code-host-unread", **found)
    found["held_commits"] = held
    if len(held) != 1:
        return _no("several-merges", **found)
    # Every recorded merge of that commit, in every factory, so another factory's is seen.
    merges = _recorded(ctx, held[0])
    found["merges"] = [m.get("effect_id") or m.get("id") for m in merges]
    if not merges or any(m.get("kind") == "done-by-owner" for m in merges):
        return _no("hand-merge", **found)
    if any(m.get("factory") != factory for m in merges):
        return _no("other-factory-merge", **found)
    task = str(((merges[0].get("evidence") or {}) if isinstance(merges[0].get("evidence"), dict) else {}).get("task") or "")
    from .effects import TASK_ID
    if not TASK_ID.match(task):
        return _no("no-task", **found)
    found["task"] = task
    text = _plan_text(ctx, factory, task, plan_dir)
    found["plan_read_from"] = plan_dir or f"factories/{factory}/plans/{task.split('/')[0]}/{task.split('/')[1]}"
    if text is None:
        return _no("no-plan", **found)
    from . import plans
    rows = plans.read_task_table(text[1]) or []
    if len(rows) < 2:
        return _no("one-row-plan", **found)
    if not SAFE.search(text[0]):
        return _no("not-safe", **found)
    return {"rollback": True, "answer": "yes", "reason": None, "why": "every pre-check holds", **found}


def _depth(ctx, factory: str) -> int:
    """The host adapter's declared rollback_depth; 0 when it can't be read."""
    from . import adapters
    try:
        name = adapters.name_for(ctx, "host", factory)
    except NsError:
        return 0
    # A host adapter is reached through the relay, so its folder may hold only its manifest.
    folder = next((d / name for d in adapters.search_dirs("host") if (d / name / "adapter.yaml").is_file()), None)
    caps = adapters.manifest(folder).get("capabilities") if folder else None
    depth = (caps or {}).get("rollback_depth")
    return depth if isinstance(depth, int) and depth >= 0 else 0


# --------------------------------------------------------------------------
# Command line

def cli(argv, ctx) -> dict:
    """``host precheck``, ``host status``, ``host deploys``, ``host logs``."""
    sub, rest = (argv[0], argv[1:]) if argv else ("", [])
    if sub == "precheck":
        p = records._parser("host precheck")
        p.add_argument("--factory", required=True)
        p.add_argument("--incident", required=True)
        p.add_argument("--target")
        p.add_argument("--plan-dir")
        a = records._parse(p, rest)
        return precheck(ctx, a.factory, a.incident, a.target, a.plan_dir)
    if sub in ("status", "deploys"):
        p = records._parser(f"host {sub}")
        p.add_argument("--factory", required=True)
        p.add_argument("--target")
        if sub == "deploys":
            p.add_argument("--since")
        a = records._parse(p, rest)
        return status(ctx, a.factory, a.target) if sub == "status" else deploys(ctx, a.factory, a.target, a.since)
    if sub == "logs":
        p = records._parser("host logs")
        p.add_argument("--factory", required=True)
        p.add_argument("--deploy", required=True)
        p.add_argument("--since")
        a = records._parse(p, rest)
        return logs(ctx, a.factory, a.deploy, a.since)
    raise UsageError("host needs a subcommand: precheck, status, deploys, logs")


__all__ = ["cli", "precheck", "status", "deploys", "logs", "reading", "window", "window_of", "NotFound"]
