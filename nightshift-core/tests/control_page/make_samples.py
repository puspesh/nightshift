"""Writes control-page/samples/: one sample nightshift/ folder per sample day of the spec.

The four days are the spec's: a normal day; a bad day (an incident, a failed release, a lead that
hasn't checked in, all threads in use, a blocked task); the first day (no factories yet); and the
edge states (idle, unknown, ended and setup-incomplete blocks). Each day's status/page.json
validates against schemas/records/page.json, and the other files are what the page reads live.
The checked-in samples must equal this script's output (tests/control_page/test_samples.py), so
run it after changing it:  python3 tests/control_page/make_samples.py
"""
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "control-page" / "samples"
TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 30, 10, 10, tzinfo=TZ)
SKILL = "0.1.0"
W, A, T, F, R = ("status/waiting.json", "status/agents.json", "status/tools.json",
                 "status/flow.json", "status/releases.json")
STAGES = ["in", "triage", "queue", "plan", "build", "review", "waiting_on_owner", "live"]
LIMITS = {"in": 300, "triage": 300, "queue": 7200, "plan": 14400, "build": 14400, "review": 7200,
          "waiting_on_owner": 14400, "live": None}


def at(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def rid(role, minutes_ago, tail):
    t = (NOW - timedelta(minutes=minutes_ago)).astimezone(timezone.utc)
    return f"{role}-{t.strftime('%Y%m%dT%H%M%S')}Z-{tail}"


def status_path(name, archived=False):
    return f"archive/{name}-2026-12-28/status.json" if archived else f"factories/{name}/status.json"


# --- the pieces of one day -------------------------------------------------------------------

def need(group, number, kind, short, minutes, factory, unblocks=0, for_=None, icon=None, tail="a1b2"):
    icon = icon or {"question": "question", "todo": "todo", "fyi": "fyi"}.get(kind) or (
        "change" if for_ == "change" else "approve")
    return {"group": group, "number": number, "request": rid("dev-lead" if factory else "orchestrator", minutes, tail),
            "kind": kind, "for": for_, "icon": icon, "factory": factory, "short": short,
            "since": at(minutes), "unblocks": unblocks, "command": f"show {number}", "source": W}


def doc_edits(numbers, minutes):
    return {"group": "doc_edits", "count": len(numbers), "numbers": numbers, "since": at(minutes),
            "short": f"{len(numbers)} doc edits in today's report", "command": "show report 2026-12-30", "source": W}


def agent(role, kind, factory, state, seen, limit=None):
    if limit is None:
        limit = 93600 if kind in ("lead", "orchestrator", "steward") else 14400
    return {"role": role, "kind": kind, "factory": factory, "state": state,
            "last_seen": at(seen) if seen is not None else None, "limit": limit, "source": A}


def block(name, state, reason, written, *, needs=(), agents=(), tasks=(), goal=None, stuck=None,
          release=None, incident=None, open_work=None, deadline=None, ended=None, setup=0,
          readable=True, archived=False):
    src = status_path(name, archived)
    chips = [{"role": a["role"], "kind": a["kind"], "state": a["state"], "last_seen": a["last_seen"]} for a in agents]
    building = [t["id"] for t in tasks if t["stage"] == "build"]
    blocked = [t["id"] for t in tasks if t.get("blocked")]
    open_work = len([t for t in tasks if t["stage"] != "done"]) if open_work is None else open_work
    return {
        "name": name, "kind": "factory", "source": src, "readable": readable,
        "written_at": at(written) if readable else None, "state": state if readable else None,
        "reason": reason if readable else None, "open_work": open_work if readable else 0,
        "run_deadline": deadline, "ended_at": ended, "setup_todos_open": setup,
        "goal": goal if readable else None, "stuck": stuck if readable else None,
        "icons": {
            "incident": {"key": incident, "source": f"factories/{name}/intake/{rid('orchestrator', 30, 'i9n8')}.md" if incident else None},
            "release": release,
            "needs_you": {"count": len(needs), "items": [n["number"] for n in needs], "source": W},
            "agents": {"running": sum(c["state"] == "running" for c in chips), "all": len(chips), "items": chips, "source": A},
            "in_progress": {"count": len(building), "items": building, "source": src},
            "blocked": {"count": len(blocked), "items": blocked, "source": src},
        },
    }


def orchestrator(in_use, max_, written=2):
    return {"name": "orchestrator", "kind": "orchestrator", "source": A, "readable": True,
            "written_at": at(written), "threads": {"in_use": in_use, "max": max_, "source": A}}


def task(id_, stage, minutes, blocked=False, waits_on=None):
    t = {"id": id_, "stage": stage, "stage_since": at(minutes), "blocked": blocked}
    if waits_on:
        t["waits_on"] = waits_on
    return t


def lead_status(name, state, reason, written, tasks, goals=(), readings=(), agents=(), requests=()):
    return {"skill": SKILL, "written_at": at(written), "factory": name, "lead_number": 1, "state": state,
            "reason": reason, "current_task": next((t["id"] for t in tasks if t["stage"] == "build"), None),
            "taken": [], "plans": [], "tasks": list(tasks),
            "last_runs": [{"run": rid(f"{name}-lead", 600, "r0r1"), "result": "done", "at": at(600)}],
            "goals": list(goals), "pending_checks": [], "open_requests": list(requests),
            "readings": list(readings), "agents": list(agents)}


def readings(mem, cpu, disk, n=24, step=30):
    out = []
    for i in range(n):
        out.append({"at": at((n - 1 - i) * step), "memory": max(5, min(98, mem - 12 + (i * 7) % 15)),
                    "cpu": max(5, min(98, cpu - 10 + (i * 5) % 13)), "disk": disk})
    out[-1].update({"memory": mem, "cpu": cpu, "disk": disk})
    return out


def flow(factories):
    def stage(k, count=0, wait=None, blocked=0, bwait=None):
        return {"count": count, "oldest_wait": wait, "blocked": blocked, "oldest_blocked_wait": bwait,
                "limit": LIMITS[k], "median": None, "finished_24h": count, "state": "green"}
    out = {"skill": SKILL, "written_at": at(4), "stages": {k: stage(k) for k in STAGES}, "bottleneck": None,
           "factories": {}}
    for name, counts in factories.items():
        out["factories"][name] = {"stages": {k: stage(k, *counts.get(k, ())) for k in STAGES}, "bottleneck": None}
    return out


def tools(failing=False):
    rows = [{"name": "code_host", "used_by": ["development:code"], "role": "code_host",
             "last_success_at": at(40 if failing else 5), "last_error_at": at(15) if failing else None,
             "last_error": "rate: 403 from the code host" if failing else None},
            {"name": "task_store", "used_by": ["development:tasks", "content:tasks"], "role": "task_store",
             "last_success_at": at(6), "last_error_at": None, "last_error": None}]
    return {"skill": SKILL, "written_at": at(15 if failing else 5), "tools": rows}


def release_row(number, short, check, minutes, factory="development"):
    return {"number": number, "short": short, "check": check, "done_at": at(minutes), "source": R}


def releases_file(rows):
    out = []
    for n, (number, short, check, minutes, factory) in enumerate(rows):
        out.append({"number": number, "effect": rid("dev-lead", minutes + 2, f"e{n}f{n}"), "title": short,
                    "short": short, "kind": "code", "factory": factory, "done_at": at(minutes),
                    "approval": rid("orchestrator", minutes + 30, f"p{n}q{n}"),
                    "check": {"state": check, "next_check_at": at(-10) if check == "waiting" else None,
                              "event": None if check == "waiting" else rid("dev-lead", minutes - 5, f"c{n}d{n}")},
                    "undo": "Revert the merge commit", "limits": None, "incident": None})
    return {"skill": SKILL, "written_at": at(4), "releases": out}


def schedules(names):
    rows = [{"id": "project:steward:06:00", "kind": "schedule", "role": "steward", "factory": None, "when": "06:00",
             "time_zone": "Asia/Singapore", "on": True, "change": rid("orchestrator", 3000, "s1s2"), "last_run_at": at(250)}]
    for n in names:
        rows.append({"id": f"{n}:{n}-lead:09:00", "kind": "schedule", "role": f"{n}-lead", "factory": n, "when": "09:00",
                     "time_zone": "Asia/Singapore", "on": True, "change": rid("orchestrator", 3000, "s3s4"), "last_run_at": at(70)})
    return {"skill": SKILL, "written_at": at(240), "schedules": rows}


def agents_file(rows):
    out = []
    for a in rows:
        out.append({"role": a["role"], "kind": a["kind"], "factory": a["factory"],
                    "thread": "coordinator" if a["kind"] == "orchestrator" else "cmsg_Example" + a["role"].replace("-", ""),
                    "model": "example-model", "lead_number": 1, "standing": a["kind"] in ("lead", "orchestrator", "steward"),
                    "state": a["state"], "started_at": at(2000), "last_seen": a["last_seen"]})
    return {"skill": SKILL, "written_at": at(2), "agents": out}


def steward(flags=0):
    return {"id": rid("steward", 250, "w1w2"), "run_at": at(250),
            "checks": [{"check": "ledger", "result": "pass", "detail": "ok"},
                       {"check": "announcements", "result": "flag" if flags else "pass", "detail": "one thread hasn't read A" if flags else "ok"}],
            "flags": [], "proposals": [], "counts_per_action": {}}


def files_for(page, statuses):
    """status_files as page.json lists them: every status file read, with its written_at."""
    rows = []
    for path, body in statuses:
        rows.append({"path": path, "readable": body is not None, "written_at": body["written_at"] if body else None})
    page["health_inputs"]["status_files"] = rows


# --- the four days ---------------------------------------------------------------------------

def common_status(ws, ag, tl, fl, rl, sc):
    return [(W, ws), (A, ag), ("status/schedules.json", sc), (T, tl), (F, fl), (R, rl)]


def day_normal():
    dev_tasks = [task("pricing-toggle/v2/T2", "build", 70), task("pricing-toggle/v2/T3", "review", 40),
                 task("pricing-toggle/v2/T4", "ready", 120)]
    content_tasks = [task("launch-post/v1/T1", "done", 900)]
    agents = [agent("orchestrator", "orchestrator", None, "running", 2), agent("steward", "steward", None, "idle", 250),
              agent("development-lead", "lead", "development", "running", 4), agent("coder-1", "worker", "development", "running", 3),
              agent("reviewer-1", "reviewer", "development", "waiting", 12), agent("content-lead", "lead", "content", "idle", 240)]
    dev_needs = [need("doable", "R-91", "approval", "Approve env var for flags", 65, "development", 2, "effect", tail="a7k2"),
                 need("doable", "R-88", "question", "Which pricing tiers first?", 115, "development", 1, tail="m3n4"),
                 need("held", "R-92", "approval", "Merge pricing toggle UI", 30, "development", 1, "merge", tail="h6j7")]
    needs = dev_needs + [doc_edits(["L-12", "L-13"], 190)]
    goal = {"goal": "G1", "value": 3, "target": 4, "pace_needed": 3, "measured_at": at(10), "measured_from": "task store", "better": "higher"}
    page = {
        "skill": SKILL, "written_at": at(1), "role": "orchestrator", "needs_you": needs,
        "blocks": [
            block("development", "running", "2 tasks in build", 4, needs=dev_needs, agents=[a for a in agents if a["factory"] == "development"],
                  tasks=dev_tasks, goal=goal, deadline=at(-230), release=release_row("P-45", "Pricing page copy", "verified", 95)),
            block("content", "idle", "Nothing queued", 240, agents=[a for a in agents if a["factory"] == "content"], tasks=content_tasks,
                  goal={"goal": "G1", "value": 2, "target": 1, "pace_needed": None, "measured_at": at(240), "measured_from": "task store", "better": "lower"}),
            orchestrator(2, 6)],
        "health_inputs": {"tools_failing": [], "agents": agents, "threads": {"in_use": 2, "max": 6, "source": A},
                          "readings": [{"factory": "development", "role": "development-lead", "at": at(4), "memory": 61, "cpu": 33, "disk": 52,
                                        "line": 85, "over": [], "source": status_path("development")}],
                          "status_files": []},
        "latest": [
            {"type": "release", "at": at(95), "id": rid("dev-lead", 97, "e0f0"), "number": "P-45", "short": "Pricing page copy", "factory": "development", "check": "verified", "source": R},
            {"type": "announcement", "at": at(130), "id": rid("orchestrator", 130, "f9z0"), "number": None, "short": "Merges paused until 14:00", "factory": None, "check": None, "source": "ledger/2026-12/" + rid("orchestrator", 130, "k2l3") + ".md"},
            {"type": "change", "at": at(220), "id": rid("orchestrator", 220, "c1v2"), "number": None, "short": "Review rounds down to 1", "factory": "development", "check": None, "source": "ledger/2026-12/" + rid("orchestrator", 220, "c1v2") + ".md"},
            {"type": "release", "at": at(1300), "id": rid("dev-lead", 1302, "e1f1"), "number": "P-44", "short": "Signup form fix", "factory": "development", "check": "verified", "source": R}],
        "freeze": [{"announcement": rid("orchestrator", 130, "f9z0"), "audience": "all", "holds": ["merge_code_pr"], "ends_at": at(-230),
                    "source": f"announcements/{rid('orchestrator', 130, 'f9z0')}/announcement.md"}],
        "published": {"artifact": None},
    }
    statuses = {"development": lead_status("development", "running", "2 tasks in build", 4, dev_tasks,
                                           goals=[{"goal": "G1", "value": 3, "target": 4, "pace_needed": 3, "measured_at": at(10), "source": "task store"},
                                                  {"goal": "G2", "value": 92, "target": 95, "pace_needed": None, "measured_at": at(10), "source": "test runner"}],
                                           readings=readings(61, 33, 52),
                                           agents=[{"role": "coder-1", "state": "running", "now": "T2 toggle UI", "last_seen": at(3)},
                                                   {"role": "reviewer-1", "state": "waiting", "now": "Waiting for T3", "last_seen": at(12)}],
                                           requests=[n["request"] for n in dev_needs]),
                "content": lead_status("content", "idle", "Nothing queued", 240, content_tasks,
                                       goals=[{"goal": "G1", "value": 2, "target": 1, "pace_needed": None, "measured_at": at(240), "source": "task store"}],
                                       readings=readings(40, 20, 30))}
    fl = flow({"development": {"queue": (1, 7200 - 2000), "build": (1, 4200), "review": (1, 2400), "waiting_on_owner": (3, 6900), "live": (1,)},
               "content": {}})
    rel = releases_file([("P-45", "Pricing page copy", "verified", 95, "development"), ("P-44", "Signup form fix", "verified", 1300, "development")])
    return page, statuses, fl, rel, tools(), agents, ["development", "content"], {rid("orchestrator", 130, "f9z0"): 5}


def day_bad():
    page, statuses, fl, rel, _, agents, names, acks = day_normal()
    agents = [dict(a) for a in agents]
    for a in agents:
        if a["role"] == "content-lead":
            a.update({"state": "running", "last_seen": at(30 * 60)})
    agents += [agent("coder-2", "worker", "development", "running", 5), agent("coder-3", "worker", "development", "blocked", 8),
               agent("incident-lead", "lead", "development", "running", 3), agent("triage-1", "triage", None, "running", 1)]
    dev_tasks = [task("pricing-toggle/v2/T2", "build", 70), task("pricing-toggle/v2/T3", "build", 40, True, ["R-90"]),
                 task("pricing-toggle/v2/T4", "ready", 120), task("site-down/v1/T1", "build", 25)]
    dev_needs = [need("incident", "R-93", "approval", "Roll back the last deploy", 18, "development", 0, "effect", "urgent", "q8w1"),
                 need("doable", "R-90", "question", "Keep the old pricing API?", 50, "development", 1, tail="b5c6"),
                 need("doable", "R-91", "approval", "Approve env var for flags", 65, "development", 2, "effect", tail="a7k2"),
                 need("held", "R-92", "approval", "Merge pricing toggle UI", 30, "development", 1, "merge", tail="h6j7")]
    dev_needs.sort(key=lambda n: (["incident", "doable", "held"].index(n["group"]), -n["unblocks"], n["since"]))
    needs = dev_needs + [doc_edits(["L-12", "L-13"], 190)]
    dev_agents = [a for a in agents if a["factory"] == "development"]
    page["needs_you"] = needs
    page["blocks"] = [
        block("development", "incident", "Site down since 09:52", 3, needs=dev_needs, agents=dev_agents, tasks=dev_tasks,
              goal=page["blocks"][0]["goal"], incident="site-down", deadline=at(-230),
              stuck={"stage": "build", "oldest_wait": 2400, "limit": 14400, "blocked": 1, "oldest_blocked_wait": 2400, "source": F},
              release=release_row("P-46", "Pricing toggle API", "failed", 22)),
        block("content", "running", "Drafting the launch post", 30 * 60, agents=[a for a in agents if a["factory"] == "content"],
              tasks=[task("launch-post/v1/T2", "build", 30 * 60)],
              goal={"goal": "G1", "value": 2, "target": 1, "pace_needed": None, "measured_at": at(30 * 60), "measured_from": "task store", "better": "lower"}),
        orchestrator(6, 6)]
    page["health_inputs"].update({
        "tools_failing": [{"name": "code_host", "last_error_at": at(15), "last_error": "rate: 403 from the code host", "last_success_at": at(40), "source": T}],
        "agents": agents, "threads": {"in_use": 6, "max": 6, "source": A},
        "readings": [{"factory": "development", "role": "development-lead", "at": at(3), "memory": 83, "cpu": 64, "disk": 91, "line": 85, "over": ["disk"], "source": status_path("development")}]})
    page["latest"] = [{"type": "release", "at": at(22), "id": rid("dev-lead", 24, "e2f2"), "number": "P-46", "short": "Pricing toggle API", "factory": "development", "check": "failed", "source": R}] + page["latest"]
    page["freeze"].append({"announcement": rid("orchestrator", 16, "f8z9"), "audience": "factory:development", "holds": ["merge_code_pr", "deploy"],
                           "ends_at": at(-6 * 60), "source": f"announcements/{rid('orchestrator', 16, 'f8z9')}/announcement.md"})
    statuses["development"] = lead_status("development", "incident", "Site down since 09:52", 3, dev_tasks,
                                          goals=statuses["development"]["goals"], readings=readings(83, 64, 91),
                                          agents=[{"role": "coder-1", "state": "running", "now": "T2 toggle UI", "last_seen": at(3)},
                                                  {"role": "coder-3", "state": "blocked", "now": "T3 waits on R-90", "last_seen": at(8)}],
                                          requests=[n["request"] for n in dev_needs])
    statuses["content"] = lead_status("content", "running", "Drafting the launch post", 30 * 60, [task("launch-post/v1/T2", "build", 30 * 60)],
                                      goals=statuses["content"]["goals"], readings=readings(40, 20, 30))
    fl = flow({"development": {"queue": (1, 3000), "build": (3, 4200, 1, 2400), "review": (0,), "waiting_on_owner": (4, 6900), "live": (1,)},
               "content": {"build": (1, 1800)}})
    rel = releases_file([("P-46", "Pricing toggle API", "failed", 22, "development"), ("P-45", "Pricing page copy", "verified", 95, "development"),
                         ("P-44", "Signup form fix", "verified", 1300, "development")])
    acks[rid("orchestrator", 16, "f8z9")] = 4
    return page, statuses, fl, rel, tools(True), agents, names, acks


def day_first():
    agents = [agent("orchestrator", "orchestrator", None, "running", 1), agent("steward", "steward", None, "idle", 30)]
    needs = [need("doable", "R-1", "approval", "Approve project settings", 20, None, 0, "setup", tail="u1u2"),
             need("doable", "R-2", "todo", "Allow the page to read files", 18, None, 0, tail="u3u4")]
    page = {"skill": SKILL, "written_at": at(1), "role": "orchestrator", "needs_you": needs, "blocks": [orchestrator(0, 6, 1)],
            "health_inputs": {"tools_failing": [], "agents": agents, "threads": {"in_use": 0, "max": 6, "source": A}, "readings": [], "status_files": []},
            "latest": [{"type": "change", "at": at(25), "id": rid("orchestrator", 25, "n1n2"), "number": None, "short": "Nightshift set up", "factory": None,
                        "check": None, "source": "ledger/2026-12/" + rid("orchestrator", 25, "n1n2") + ".md"}],
            "freeze": [], "published": {"artifact": None}}
    return page, {}, flow({}), releases_file([]), {"skill": SKILL, "written_at": at(20), "tools": []}, agents, [], {}


def day_states():
    agents = [agent("orchestrator", "orchestrator", None, "running", 2), agent("steward", "steward", None, "idle", 250),
              agent("content-lead", "lead", "content", "idle", 180), agent("research-lead", "lead", "research", "running", 40),
              agent("marketing-lead", "lead", "marketing", "idle", 60)]
    m_needs = [need("doable", "R-7", "todo", "Connect the task store", 55, "marketing", 0, tail="t1t2"),
               need("doable", "R-8", "approval", "Approve marketing goals", 50, "marketing", 0, "setup", tail="t3t4")]
    page = {"skill": SKILL, "written_at": at(1), "role": "orchestrator", "needs_you": m_needs,
            "blocks": [
                block("content", "idle", "Nothing queued", 180, agents=[a for a in agents if a["factory"] == "content"],
                      tasks=[task("launch-post/v1/T1", "done", 900)]),
                block("research", None, None, None, agents=[a for a in agents if a["factory"] == "research"], readable=False),
                block("old-site", "ended", "Ended: replaced by the new site", 2 * 24 * 60, ended=at(2 * 24 * 60), archived=True),
                block("marketing", "setup", "Waiting on setup to-dos", 60, needs=m_needs, agents=[a for a in agents if a["factory"] == "marketing"], setup=2),
                orchestrator(1, 6)],
            "health_inputs": {"tools_failing": [], "agents": agents, "threads": {"in_use": 1, "max": 6, "source": A}, "readings": [], "status_files": []},
            "latest": [], "freeze": [], "published": {"artifact": None}}
    statuses = {"content": lead_status("content", "idle", "Nothing queued", 180, [task("launch-post/v1/T1", "done", 900)]),
                "research": None,
                "old-site": lead_status("old-site", "ended", "Ended: replaced by the new site", 2 * 24 * 60, []),
                "marketing": lead_status("marketing", "setup", "Waiting on setup to-dos", 60, [])}
    fl = flow({"content": {}, "marketing": {}})
    return page, statuses, fl, releases_file([]), tools(), agents, ["content", "research", "marketing"], {}


DAYS = {"normal": day_normal, "bad": day_bad, "first": day_first, "states": day_states}


def dump(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n")


def build(out=OUT):
    if out.exists():
        shutil.rmtree(out)
    meta = {"now": NOW.isoformat(), "days": list(DAYS)}
    for day, make in DAYS.items():
        page, statuses, fl, rel, tl, agents, names, acks = make()
        base = out / day / "nightshift"
        waiting = {"skill": SKILL, "written_at": at(3), "items": [], "plan_prs": [], "pending_checks": [], "queued": []}
        sc = schedules(names)
        ag = agents_file(agents)
        live = common_status(waiting, ag, tl, fl, rel, sc)
        for name, body in statuses.items():
            archived = name == "old-site"
            live.append((status_path(name, archived), body))
        if day == "bad":  # the lead wrote again after the rebuild: the page shows page.json's age
            newer = dict(statuses["development"], written_at=at(0))
            files_for(page, live)
            live = [(p, newer if p == status_path("development") else b) for p, b in live]
        else:
            files_for(page, live)
        for path, body in live:
            if body is None:
                (base / path).parent.mkdir(parents=True, exist_ok=True)
                (base / path).write_text('{"skill": "0.1.0", "written_at": "2026-12-3')  # cut off: can't be read
            else:
                dump(base / path, body)
        dump(base / "status" / "page.json", page)
        dump(base / "steward" / "latest.json", steward(1 if day == "bad" else 0))
        for ann, n in acks.items():
            for i in range(n):
                (base / "announcements" / ann / "acks").mkdir(parents=True, exist_ok=True)
                (base / "announcements" / ann / "acks" / f"thread-example-{i}.md").write_text(
                    f"---\nthread: thread-example-{i}\nrole: agent-{i}\nread_at: '{at(10)}'\n---\n")
        if day != "first":
            (base / "reports").mkdir(parents=True, exist_ok=True)
            for d in ("2026-12-28", "2026-12-29", "2026-12-30"):
                (base / "reports" / f"{d}.md").write_text(f"---\ndate: '{d}'\n---\n\nSample report.\n")
    dump(out / "days.json", meta)


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
