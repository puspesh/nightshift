"""Approval rules (AR-n): rule check, rule suspend and rule revoke (docs/cli.md, "rule"; docs/formats.md, "Approval rules").

A rule lets the orchestrator approve a class of similar plans approved on a card without a card each
time. ``rule check`` evaluates, for one plan request, every condition in the rule's ``when``, its
reviewer condition and every fixed exclusion (checked even when ``when`` leaves it out), each against
the frozen plan (``v<N>/``) and the request, never by a factory name. ``rule suspend`` records a bad
outcome: a ``rule`` ledger event cites the evidence, then the rule's status becomes ``suspended``.

A rule's standing comes from the ledger, never from its file alone: the newest ``rule`` event for its
id must be ``added`` or ``changed``, cite a change that was applied (status ``active``) and carries
``rules/AR-<n>.md``, and its ``hash`` must equal the hash of the rule file as it stands. No event, a
newer ``suspended`` or ``revoked`` event, or a file edited since, refuses (exit 3). Every check fails
closed: a file it needs that is missing or unreadable fails the conditions that read it.

The readers are the ones other commands use: the task table through the task store's own
``from_plan.py`` parser and the envelope through ``plans.read_envelope`` and ``plans.beyond_envelope``
(as ``tasks from-plan`` does, card-plans D2), the effective registry from ``nslib.effective``, intake
``trust`` from the intake file, and models from status/agents.json.

The reviewer condition (decision D1, its source settled as D2): each reviewer records its own verdict
as a ``review`` ledger event (``ledger append review``) for the factory, the plan ``<slug>/v<N>`` and the
hash of the whole frozen folder (``ns.py hash --tree``: design.md, work-plan.md and decisions.md). Only reviews of the request's factory, plan and frozen hashes count, and for
each role only its latest one, so a pass followed by a fail is a fail. The first role whose latest
review passes is the plan's own reviewer; any other is a fresh reviewer. Each must be a reviewer of
the factory in status/agents.json (ended agents included), and a fresh reviewer's model must differ
from both the lead's (the role that wrote the request, a lead of the factory) and the plan reviewer's.
"""

from __future__ import annotations

import os
import re
import secrets as _secrets
from datetime import date
from pathlib import Path

from . import CheckFailed, NotFound, Refused, UsageError, hashing, records

RULE_ID = re.compile(r"^AR-[1-9][0-9]*$")
SIZES = ("S", "M", "L")
ENVELOPE_KEYS = ("threads_at_once", "threads_per_day", "review_rounds", "deadline", "largest_plan")
KINDS = ("max_size", "touches_only", "no_new_effect_types", "inside_envelope", "trusted_input")
EXCLUSIONS = ("plan_only", "no_product_decision", "no_policy_change", "trusted_input", "inside_envelope")

# An effect type as the plan's Effects section names it: a backticked snake_case name with an underscore.
EFFECT_NAME = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
# A heading that names a change to goals, policy, guardrails, roles or limits.
POLICY_WORDS = re.compile(r"\b(goals?|policy|policies|guardrails?|roles?|limits?)\b", re.I)
CHANGE_WORDS = re.compile(r"\b(change|changes|changed|new|add|adds|raise|raises|lower|lowers|loosen|tighten)\b", re.I)


# --------------------------------------------------------------------------
# Reading

def rule_path(root, rule_id: str) -> Path:
    if not isinstance(rule_id, str) or not RULE_ID.match(rule_id):
        raise UsageError(f"bad rule id {rule_id!r}: AR-<n>")
    return Path(root) / "rules" / f"{rule_id}.md"


def read_rule(root, rule_id: str) -> tuple[dict, str, Path]:
    path = rule_path(root, rule_id)
    if not path.is_file():
        raise NotFound(f"no rule {rule_id} (rules/{rule_id}.md)")
    fields, body = records.read(path)
    return fields, body, path


def standing(root, rule_id: str, text: str | None = None) -> tuple[dict | None, str | None]:
    """(the newest rule event for the id, None) when it is in force by the ledger, else (event, why not).

    With ``text`` (the rule file as it stands), the event's hash must match it too.
    """
    from . import effective, ledger
    evs = [e for e in ledger.events(root, kind="rule") if e.get("rule") == rule_id]
    if not evs:
        return None, f"no rule event for {rule_id} in the ledger: nothing shows the owner approved it"
    ev = evs[-1]
    if ev.get("action") not in ("added", "changed"):
        return ev, f"{rule_id} was {ev.get('action')} by ledger event {ev.get('id')}"
    if ev.get("change") in [e.get("change") for e in evs[:-1]]:
        return ev, (f"ledger event {ev.get('id')} cites change {ev.get('change')}, which an earlier rule event "
                    f"already cited: lifting a suspension takes a new change the owner approves")
    try:
        change, _, files, _ = effective.read_change(root, str(ev.get("change") or ""))
    except Exception:
        return ev, f"ledger event {ev.get('id')} cites no change that exists ({ev.get('change')!r})"
    if change.get("status") != "active" or f"rules/{rule_id}.md" not in files:
        return ev, (f"change {ev.get('change')} behind ledger event {ev.get('id')} isn't an applied change "
                    f"that carries rules/{rule_id}.md")
    if text is not None and hashing.digest(text) != ev.get("hash"):
        return ev, f"rules/{rule_id}.md doesn't match ledger event {ev.get('id')}: it was edited outside a change"
    return ev, None


def _need_orchestrator(ctx, what: str) -> None:
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused(f"only the orchestrator runs {what}")


def _today(ctx) -> date:
    return ctx.now.date()


def _section(text: str, title: str) -> str | None:
    """The text under a level-2 heading, or None when there is no such heading."""
    out, inside, found = [], False, False
    for line in text.replace("\r\n", "\n").split("\n"):
        if re.match(r"^##\s", line):
            if inside:
                break
            inside = line[2:].strip().lower() == title.lower()
            found = found or inside
            continue
        if inside:
            out.append(line)
    return "\n".join(out) if found else None


def _run_records(root, factory: str, plan: str) -> list[dict]:
    """The factory's run records for the plan, oldest first."""
    runs = Path(root) / "factories" / factory / "runs"
    out = []
    for p in sorted(runs.glob("*/*.md")) if runs.is_dir() else []:
        try:
            fields, _ = records.read(p)
        except Exception:  # it might be this plan's: trusted_input fails on it
            out.append({"unreadable": p.name})
            continue
        if fields.get("plan") == plan:
            out.append(fields)
    return sorted(out, key=lambda f: (0 if "unreadable" in f else 1, str(f.get("written_at") or "")))


def _agent(root, role):
    for a in records.load_agents(root, include_ended=True):
        if a.get("role") == role:
            return a
    return None


# --------------------------------------------------------------------------
# The conditions: each returns (passed, one line of evidence)

def _max_size(value, plan):
    over = [f"{r.get('id')} is {r.get('size') or 'unsized'}" for r in plan["rows"]
            if r.get("size") not in SIZES or SIZES.index(r["size"]) > SIZES.index(value)]
    if over:
        return False, f"over {value}: {', '.join(over)}"
    return True, f"{len(plan['rows'])} task(s), each at most {value}"


def _touch_paths(plan):
    for r in plan["rows"]:
        for t in plan["fp"]._list(r.get("touches") or ""):
            yield r.get("id"), plan["fp"].split_touch(t, plan["places"])[1]


def _touches_only(value, plan):
    from .validate import glob_within
    outside = [f"{tid}: {path}" for tid, path in _touch_paths(plan)
               if not any(glob_within(path, g) for g in value)]
    if outside:
        return False, f"outside {', '.join(value)}: {'; '.join(outside)}"
    return True, f"every touch is inside {', '.join(value)}"


def _no_new_effect_types(value, plan):
    if plan["design"] is None:
        return False, "the frozen plan has no readable design.md"
    section = _section(plan["design"], "Effects")
    if section is None:
        return False, "design.md has no Effects section"
    named = sorted(set(EFFECT_NAME.findall(section)))
    known = set((plan["rules"].get("effects") or {}))
    new = [n for n in named if n not in known]
    if new:
        return False, f"not in the factory's effective registry: {', '.join(new)}"
    return True, f"Effects names {', '.join(named) or 'no effect type'}; all in the effective registry"


def _inside_envelope(value, plan):
    from . import plans
    env = plan["rules"].get("envelope") if isinstance(plan["rules"].get("envelope"), dict) else {}
    unset = [k for k in ENVELOPE_KEYS if env.get(k) in (None, "")]
    if unset:  # the shared reader lets a limit the factory doesn't set pass; a rule can't show "inside" then
        return False, f"the factory's envelope sets no {', '.join(unset)}"
    beyond = plans.beyond_envelope(plans.read_envelope(plan["work"]), plan["rows"], env)
    if beyond:
        return False, "; ".join(beyond)
    return True, "the plan's envelope table is inside the factory's envelope"


INTAKE_TRIGGERS = ("request", "event", "hand-off", "proposal")  # trigger kinds that come with an intake item


def _lead_status_files(root, factory: str):
    fdir = Path(root) / "factories" / factory
    return sorted(fdir.glob("status.json")) + sorted(fdir.glob("status-*.json"))


def _trusted_input(value, plan):
    """The plan's input, found three ways: the run records' triggers, the leads' taken intake items not
    tied to another plan's run, and intake items that name the plan or its request. Fails closed."""
    import json
    root, factory = Path(plan["root"]), plan["factory"]
    if not plan["runs"]:
        return False, f"no run record of the factory names plan {plan['ref']}, so its input can't be shown"
    problems, intakes = [], []
    problems += [f"run record {r['unreadable']} can't be read" for r in plan["runs"] if "unreadable" in r]
    for r in (r for r in plan["runs"] if "unreadable" not in r):
        trig = r.get("trigger") if isinstance(r.get("trigger"), dict) else {}
        if trig.get("intake"):
            intakes.append(trig["intake"])
        elif trig.get("kind") != "schedule":
            problems.append(f"run {r.get('id')} was started by a {trig.get('kind') or 'missing'} trigger "
                            f"but names no intake item")
    other_runs = set()
    for p in sorted((root / "factories" / factory / "runs").glob("*/*.md")):
        try:
            f, _ = records.read(p)
        except Exception:
            continue  # already a problem above
        trig = f.get("trigger") if isinstance(f.get("trigger"), dict) else {}
        if f.get("plan") != plan["ref"] and trig.get("intake"):
            other_runs.add(trig["intake"])
    for p in _lead_status_files(root, factory):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            problems.append(f"{p.name} can't be read, so the items the lead took can't be checked")
            continue
        for e in data.get("taken") or [] if isinstance(data, dict) else []:
            if isinstance(e, dict) and e.get("decision") == "taken" and e.get("intake") not in other_runs:
                intakes.append(e.get("intake"))
    idir = root / "factories" / factory / "intake"
    for p in sorted(idir.glob("*.md")) if idir.is_dir() else []:
        text = _text(p)
        if text is None:
            problems.append(f"intake {p.stem} can't be read, so it can't be shown not to be the plan's input")
        elif plan["ref"] in text or plan["request"] in text:
            intakes.append(p.stem)
    for iid in dict.fromkeys(i for i in intakes if i):
        p = idir / f"{iid}.md"
        try:
            trust = records.read(p)[0].get("trust")
        except Exception:
            problems.append(f"intake {iid} not found or unreadable")
            continue
        if trust != "trusted":
            problems.append(f"intake {iid} is {trust or 'of unknown trust'}")
    if problems:
        return False, "; ".join(problems)
    found = list(dict.fromkeys(i for i in intakes if i))
    return True, f"intake {', '.join(found)} trusted" if found else "scheduled run: no intake item behind the plan"


def _lead(plan):
    """(the plan's lead, None) or (None, why not): the request's writer, a lead of the factory in
    status/agents.json; a design.md that names another lead fails."""
    lead = plan["req"].get("role")
    a = _agent(plan["root"], lead) if lead else None
    if not a or a.get("kind") != "lead" or a.get("factory") != plan["factory"]:
        return None, f"the request's writer {lead!r} isn't a lead of factory {plan['factory']} in status/agents.json"
    named = plan["design_fields"].get("lead") if plan["design_fields"] is not None else None
    if plan["design_fields"] is None or named != lead:
        return None, f"design.md names lead {named!r}, not the request's writer {lead}"
    return lead, None


def _reviewer(value, plan):
    from . import ledger
    lead, why = _lead(plan)
    if why:
        return False, why
    latest = {}
    for ev in ledger.events(plan["root"], kind="review", factory=plan["factory"]):
        if ev.get("plan") == plan["ref"] and plan["tree"] and ev.get("hash") == plan["tree"]:
            latest[ev.get("role")] = ev  # ledger order: a role's latest review counts
    passing = sorted((ev for ev in latest.values() if ev.get("result") == "pass"),
                     key=lambda e: (str(e.get("written_at") or ""), str(e.get("id") or "")))
    if not passing:
        failed = [r for r, ev in latest.items() if ev.get("result") != "pass"]
        return False, (f"no passing review of {plan['ref']} at the hash of its whole frozen folder"
                       + (f"; latest from {', '.join(failed)} is fail" if failed else ""))
    reviewers = [ev["role"] for ev in passing]
    models = {}
    for role in [lead] + reviewers:
        a = _agent(plan["root"], role)
        if a is None:
            return False, f"{role} isn't in status/agents.json"
        if role != lead and (a.get("kind") != "reviewer" or a.get("factory") != plan["factory"]):
            return False, f"{role} isn't a reviewer of factory {plan['factory']} in status/agents.json"
        if not a.get("model"):
            return False, f"{role} has no model in status/agents.json"
        models[role] = a["model"]
    own = reviewers[0]
    if len(reviewers) < 2:
        return False, f"only the plan's own reviewer {own} passed it; no fresh reviewer"
    for fresh in reviewers[1:]:
        if models[fresh] not in (models[lead], models[own]):
            return True, (f"fresh reviewer {fresh} on {models[fresh]}; lead {lead} on {models[lead]}, "
                          f"plan reviewer {own} on {models[own]}")
    return False, (f"no fresh reviewer on another model: {', '.join(f'{r} on {models[r]}' for r in reviewers[1:])}; "
                   f"lead {lead} on {models[lead]}, plan reviewer {own} on {models[own]}")


def _plan_only(value, plan):
    """For a plan, and asking for exactly the frozen files it names (what plan check checks)."""
    if plan["frozen"] is None:
        return False, "the frozen plan has no readable design.md and work-plan.md to hash"
    asked = {h.get("effect"): h.get("hash") for h in plan["asked"] or [] if isinstance(h, dict)}
    off = [h["effect"] for h in plan["frozen"] if asked.get(h["effect"]) != h["hash"]]
    if off:
        return False, f"request {plan['request']}'s hashes don't match the frozen {', '.join(off)}"
    return True, f"request {plan['request']} is for: plan, at the frozen files' hashes"


HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
KEY_LINE = re.compile(r"^\s*(?:[-*+]\s*)?([A-Za-z][A-Za-z _]*?)\s*:\s*(.*)$")
D_HEAD = re.compile(r"^D[1-9][0-9]*\s*:")
TITLE = re.compile(r"Decisions(?::\s+[a-z0-9][a-z0-9-]*)?")  # "# Decisions" or "# Decisions: <plan slug>"
NONE_LINE = re.compile(r"None(?: open| yet)?\.?")  # the whole line, nothing after it (D4)


def _decision_blocks(text: str):
    """([(heading, {key: value}), ...], problems). Only D blocks may hold anything. Outside them stand
    blank lines, one top-level ``#`` title before the first decision, which is ``Decisions`` or
    ``Decisions: <plan slug>`` and nothing else, and lines that are exactly
    ``None``, ``None open`` or ``None yet`` (each with or without a full stop). Anything else is a problem:
    a second ``#`` heading anywhere, a line that starts with "None" and goes on, other free text, a heading
    that isn't ``D<n>: ...``, a line in a block that isn't ``key: value``, or a repeated key."""
    blocks, problems, cur, titled = [], [], None, False
    for n, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if not line.strip():
            continue
        h = HEADING.match(line)
        if h:
            if len(h[1]) == 1:
                if titled or blocks:
                    problems.append(f"line {n}: a second # heading: {h[2].strip()[:60]!r}")
                    cur = None
                else:
                    titled = True  # the title
                    if not TITLE.fullmatch(h[2].strip()):
                        problems.append(f"line {n}: the title {h[2].strip()[:60]!r} isn't "
                                        "'Decisions' or 'Decisions: <plan slug>'")
                continue
            if not D_HEAD.match(h[2].strip()):
                problems.append(f"line {n}: heading {h[2].strip()!r} isn't a decision D<n>: ...")
                cur = None
                continue
            cur = (h[2].strip(), {})
            blocks.append(cur)
            continue
        if cur is None:
            if not NONE_LINE.fullmatch(line.strip()):
                problems.append(f"line {n}: text outside a decision: {line.strip()[:60]!r}")
            continue
        m = KEY_LINE.match(line)
        if not m:
            problems.append(f"line {n}: not key: value in {cur[0]}")
            continue
        key = m[1].strip().lower().replace(" ", "_")
        if key in cur[1]:
            problems.append(f"{cur[0]} gives {key} twice")
        cur[1][key] = m[2].strip().lower()
    return blocks, problems


def _no_product_decision(value, plan):
    if plan["decisions"] is None:
        return False, "the frozen plan has no readable decisions.md"
    if plan["design"] is None:
        return False, "the frozen plan has no readable design.md"
    blocks, found = _decision_blocks(plan["decisions"])
    deciders = {a.get("role") for a in records.load_agents(plan["root"], include_ended=True)
                if a.get("factory") == plan["factory"]}
    for head, fields in blocks:
        missing = [k for k in ("size", "status", "decided_by") if not fields.get(k)]
        if missing:
            found.append(f"{head} has no readable {', '.join(missing)}")
            continue
        if fields["size"] != "minor":
            found.append(f"{head} is {fields['size']}, not minor")
        if fields["status"] != "settled":
            found.append(f"{head} is {fields['status']}, not settled")
        if fields["decided_by"] not in deciders:
            found.append(f"{head} was decided by {fields['decided_by']}, not a role of the factory")
    opened = _section(plan["design"], "Open decisions")
    if opened is None:
        found.append("design.md has no Open decisions section")
    else:
        text = opened.strip()
        if text and not re.match(r"^none\b", text, re.I):
            found.append(f"design.md has open decisions: {text.splitlines()[0][:80]}")
    if found:
        return False, "; ".join(found)
    return True, (f"{len(blocks)} decision(s), each minor, settled and decided by a role of the factory; "
                  "design.md has none open")


POLICY_GLOBS = ("nightshift.yaml", "principles.md", "rules/**", "factories/*/factory.yaml")


def _policy_paths(root) -> list[str]:
    """Every path a policy change would write, as globs, bare and under nightshift/ (both forms of a touch)."""
    paths = list(POLICY_GLOBS)
    for ctx_dir in (Path(root) / "context", *sorted((Path(root) / "factories").glob("*/context"))):
        for p in sorted(ctx_dir.rglob("*.md")) if ctx_dir.is_dir() else []:
            try:
                kind = records.read(p)[0].get("kind")
            except Exception:
                kind = "policy"  # a context doc that can't be read can't be shown not to be policy
            if kind == "policy":
                paths.append(p.relative_to(root).as_posix())
    return paths + ["nightshift/" + x for x in paths]


def _no_policy_change(value, plan):
    from .validate import globs_overlap
    if plan["design"] is None:
        return False, "the frozen plan has no readable design.md"
    found = []
    for line in plan["design"].replace("\r\n", "\n").split("\n"):
        m = re.match(r"^#{2,3}\s+(.*)$", line)
        if m and POLICY_WORDS.search(m[1]) and CHANGE_WORDS.search(m[1]):
            found.append(f"design.md heading {m[1].strip()!r}")
    policy = _policy_paths(plan["root"])
    for tid, path in _touch_paths(plan):
        hit = next((g for g in policy if globs_overlap(path, g)), None)
        if hit:
            found.append(f"{tid} touches {path}, which can match {hit}")
    if found:
        return False, "; ".join(found)
    return True, "no change to goals, policy, guardrails, roles or limits, and no touch can match a policy file"


CHECKS = {"max_size": _max_size, "touches_only": _touches_only, "no_new_effect_types": _no_new_effect_types,
          "inside_envelope": _inside_envelope, "trusted_input": _trusted_input, "reviewer": _reviewer,
          "plan_only": _plan_only, "no_product_decision": _no_product_decision,
          "no_policy_change": _no_policy_change}


# --------------------------------------------------------------------------
# rule check

def _covers(rule: dict, factory) -> bool:
    f = rule.get("factories")
    return f == "all" or (isinstance(f, list) and factory in f)


def _expired(rule: dict, ctx) -> bool:
    try:
        return _today(ctx) > date.fromisoformat(str(rule.get("expires")))
    except ValueError:
        return True  # an expiry that can't be read is no permission


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _front(path: Path) -> dict | None:
    try:
        return records.read(path)[0]
    except Exception:
        return None


def _read_request(ctx, request_id: str) -> dict:
    records.check_id(request_id, "request id")
    req_path = Path(ctx.root) / "requests" / f"{request_id}.md"
    if not req_path.is_file():
        raise NotFound(f"no request {request_id}")
    return records.read(req_path)[0]


def check(ctx, rule_id: str, request_id: str) -> dict:
    _need_orchestrator(ctx, "rule check")
    rule, _, path = read_rule(ctx.root, rule_id)
    _, why = standing(ctx.root, rule_id, path.read_text(encoding="utf-8"))
    if why:
        raise Refused(why)
    if rule.get("status") != "active":
        raise Refused(f"{rule_id} is {rule.get('status') or 'without a status'}, not active")
    if _expired(rule, ctx):
        raise Refused(f"{rule_id} expired on {rule.get('expires')}")
    from . import effective, plans
    req = _read_request(ctx, request_id)
    if req.get("for") != "plan":
        raise Refused(f"request {request_id} is not for a plan (for: {req.get('for')!r}); a rule covers plans only")
    factory = req.get("factory")
    if not factory or not _covers(rule, factory):
        raise Refused(f"{rule_id} doesn't cover factory {factory!r} (factories: {rule.get('factories')})")
    ref = req.get("plan")
    m = re.match(r"^([a-z0-9]+(?:-[a-z0-9]+)*)/v([1-9][0-9]*)$", str(ref or ""))
    if not m:
        raise NotFound(f"request {request_id} names no frozen plan (plan: {ref!r})")
    folder = plans.frozen_dir(ctx.root, factory, m[1], int(m[2]))
    if not folder.is_dir():
        raise NotFound(f"no frozen v{m[2]}/ for plan {m[1]} in factory {factory}")
    work = _text(folder / "work-plan.md") or ""
    fp, store = plans._from_plan(ctx, factory)
    try:
        rows = fp.read_table(work)
    except UsageError:
        rows = []
    scope, _ = getattr(store, "plan_limits", lambda root, f, a: (None, None))(ctx.root, factory, None)
    rules, _ = effective.effective(ctx.root, factory)
    plan = {"root": ctx.root, "factory": factory, "ref": ref, "request": request_id, "rows": rows, "fp": fp,
            "places": list(scope or {}), "work": work, "rules": rules,
            "design": _text(folder / "design.md"), "decisions": _text(folder / "decisions.md"),
            "runs": _run_records(ctx.root, factory, ref),
            "req": req, "design_fields": _front(folder / "design.md"),
            "tree": hashing.digest_tree(folder) if all((folder / n).is_file() for n in plans.FILES) else None,
            "asked": req.get("hashes"),
            "frozen": plans.file_hashes(folder) if all((folder / n).is_file() for n in plans.HASHED) else None}

    names = [c.get("kind") for c in rule.get("when") or [] if isinstance(c, dict)]
    values = {c.get("kind"): c.get("value") for c in rule.get("when") or [] if isinstance(c, dict)}
    order = [n for n in names if n in KINDS] + ["reviewer"] + [e for e in EXCLUSIONS if e not in names]
    conditions = []
    for name in dict.fromkeys(order):
        passed, evidence = CHECKS[name](values.get(name, True), plan)
        conditions.append({"name": name, "result": "pass" if passed else "fail", "evidence": evidence})
    if not rows:
        conditions = [dict(c, result="fail", evidence="work-plan.md has no task table") if c["name"] in
                      ("max_size", "touches_only", "inside_envelope") else c for c in conditions]
    failed = [c["name"] for c in conditions if c["result"] == "fail"]
    out = {"rule": rule_id, "request": request_id, "passed": not failed, "conditions": conditions}
    if failed:
        err = CheckFailed(f"{rule_id} doesn't cover request {request_id}: {', '.join(failed)} failed; "
                          f"the plan goes to the owner on a card")
        err.result = out
        raise err
    return out


# --------------------------------------------------------------------------
# rule suspend

def _stop(ctx, rule_id: str, rule: dict, body: str, path: Path, status: str, last: dict | None,
          source: dict, reason: str) -> dict:
    """Put a rule out of force: the ``rule`` event first, since a rule's standing comes from the ledger, then
    the file's ``status``, which mirrors it. Each half that is already done is left as it is, so a retry
    finishes a stop that broke off between the two."""
    from . import ledger
    logged = last is not None and last.get("action") == status
    if rule.get("status") == status:
        text = path.read_text(encoding="utf-8")  # the file is done: only its event is missing
    else:
        when = last["written_at"] if logged else records.now_iso(ctx)  # the event's hash is of this exact text
        text = records.join_front_matter(dict(rule, status=status, written_at=when), body)
    if logged:
        eid = last["id"]
        if hashing.digest(text) != last.get("hash"):
            raise Refused(f"{rule_id} is already {status} by ledger event {eid}, but rules/{rule_id}.md was edited "
                          f"since, so its status can't be set from that event; the rule stays out of force")
    else:
        eid, _ = ledger.append(ctx, "rule", factory=None, source=source, hash=hashing.digest(text),
                               fields={"rule": rule_id, "action": status, "reason": reason,
                                       "short": f"{rule_id} {status}"})
    if rule.get("status") != status:
        tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    return {"rule": rule_id, "status": status, "event": eid}


def _last_event(root, rule_id: str) -> dict | None:
    from . import ledger
    evs = [e for e in ledger.events(root, kind="rule") if e.get("rule") == rule_id]
    return evs[-1] if evs else None


def suspend(ctx, rule_id: str, reason: str, source: str) -> dict:
    from . import ledger
    _need_orchestrator(ctx, "rule suspend")
    if not reason or not str(reason).strip():
        raise UsageError("rule suspend needs --reason")
    src = ledger.parse_source(source)  # a bad source stops it before anything is written
    rule, body, path = read_rule(ctx.root, rule_id)
    last = _last_event(ctx.root, rule_id)
    logged = last is not None and last.get("action") == "suspended"
    if not (logged and rule.get("status") == "active"):  # else the event is written and only the file is left
        _, why = standing(ctx.root, rule_id)
        if why:
            raise Refused(f"{why}; only a rule in force is suspended")
        if rule.get("status") not in ("active", "suspended"):  # suspended here: only its event is missing
            raise Refused(f"{rule_id} is {rule.get('status') or 'without a status'}, not active; "
                          f"only an active rule is suspended")
    return _stop(ctx, rule_id, rule, body, path, "suspended", last, src, str(reason).strip())


# --------------------------------------------------------------------------
# rule revoke

REVOKE_SOURCES = ("card", "message")


def revoke(ctx, rule_id: str, reason: str, source: str) -> dict:
    """The owner's own word to revoke applies at once, as a tightening: a ``rule`` event citing the owner's
    card or message, then ``status: revoked``. A revoked rule comes back only through a new change."""
    from . import ledger
    _need_orchestrator(ctx, "rule revoke")
    if not reason or not str(reason).strip():
        raise UsageError("rule revoke needs --reason")
    src = ledger.parse_source(source)
    if src["kind"] not in REVOKE_SOURCES:
        raise Refused(f"a revoke is the owner's own word: cite their card or message, not {src['kind']}:")
    rule, body, path = read_rule(ctx.root, rule_id)
    last = _last_event(ctx.root, rule_id)
    if rule.get("status") == "revoked" and last is not None and last.get("action") == "revoked":
        raise Refused(f"{rule_id} is already revoked; it comes back only through a new change the owner approves")
    return _stop(ctx, rule_id, rule, body, path, "revoked", last, src, str(reason).strip())


# --------------------------------------------------------------------------
# CLI

def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("rule needs a subcommand: check, suspend, revoke")
    sub, rest = argv[0], argv[1:]
    if sub == "check":
        p = records._parser("rule check")
        p.add_argument("--rule", required=True)
        p.add_argument("--request", required=True)
        a = records._parse(p, rest)
        return check(ctx, a.rule, a.request)
    if sub == "suspend":
        p = records._parser("rule suspend")
        p.add_argument("--rule", required=True)
        p.add_argument("--reason", required=True)
        p.add_argument("--source", required=True)
        a = records._parse(p, rest)
        return suspend(ctx, a.rule, a.reason, a.source)
    if sub == "revoke":
        p = records._parser("rule revoke")
        p.add_argument("--rule", required=True)
        p.add_argument("--reason", required=True)
        p.add_argument("--source", required=True)
        a = records._parse(p, rest)
        return revoke(ctx, a.rule, a.reason, a.source)
    raise UsageError(f"unknown subcommand: rule {sub}")
