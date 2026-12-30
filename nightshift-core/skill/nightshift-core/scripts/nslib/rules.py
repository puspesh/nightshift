"""Approval rules (AR-n): rule check and rule suspend (docs/cli.md, "rule"; docs/formats.md, "Approval rules").

A rule lets the orchestrator approve a class of similar plans approved on a card without a card each
time. ``rule check`` evaluates, for one plan request, every condition in the rule's ``when``, its
reviewer condition and every fixed exclusion (checked even when ``when`` leaves it out), each against
the frozen plan (``v<N>/``) and the request, never by a factory name. ``rule suspend`` records a bad
outcome: the rule's status becomes ``suspended`` and a ``rule`` ledger event cites the evidence.

The readers are the ones other commands use: the task table through the task store's own
``from_plan.py`` parser and the envelope through ``plans.read_envelope`` and ``plans.beyond_envelope``
(as ``tasks from-plan`` does, card-plans D2), the effective registry from ``nslib.effective``, intake
``trust`` from the intake file, and models from status/agents.json.

The reviewer condition (decision D1, its source settled as D2): the lead's run records for the plan
(``plan: <slug>/v<N>``) name each review of the plan in a ``timeline`` note of the one form
``REVIEW_NOTE``. The first role named is the plan's own reviewer; any other is a fresh reviewer. Each
must be a reviewer in status/agents.json (ended agents included), and the fresh reviewer's model
must differ from both the lead's and the plan reviewer's.
"""

from __future__ import annotations

import fnmatch
import os
import re
import secrets as _secrets
from datetime import date
from pathlib import Path

from . import CheckFailed, NotFound, Refused, UsageError, hashing, records

RULE_ID = re.compile(r"^AR-[1-9][0-9]*$")
SIZES = ("S", "M", "L")
KINDS = ("max_size", "touches_only", "no_new_effect_types", "inside_envelope", "trusted_input")
EXCLUSIONS = ("plan_only", "no_product_decision", "no_policy_change", "trusted_input", "inside_envelope")

# The one form of a plan review in a lead's run record timeline note; the parser below and the lead's
# role text both use it.
REVIEW_NOTE = "plan review: {role} passed"
REVIEW_RE = re.compile(r"^plan review: (?P<role>[a-z0-9]+(?:-[a-z0-9]+)*) passed$")

# An effect type as the plan's Effects section names it: a backticked snake_case name with an underscore.
EFFECT_NAME = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
# A heading that names a change to goals, policy, guardrails, roles or limits.
POLICY_WORDS = re.compile(r"\b(goals?|policy|policies|guardrails?|roles?|limits?)\b", re.I)
CHANGE_WORDS = re.compile(r"\b(change|changes|changed|new|add|adds|raise|raises|lower|lowers|loosen|tighten)\b", re.I)
POLICY_FILES = ("nightshift.yaml", "principles.md", "factory.yaml")


def review_note(role: str) -> str:
    return REVIEW_NOTE.format(role=role)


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
        except Exception:  # an unreadable run record names no review and no input
            continue
        if fields.get("plan") == plan:
            out.append(fields)
    return sorted(out, key=lambda f: str(f.get("written_at") or ""))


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
    section = _section(plan["design"], "Effects") or ""
    named = sorted(set(EFFECT_NAME.findall(section)))
    known = set((plan["rules"].get("effects") or {}))
    new = [n for n in named if n not in known]
    if new:
        return False, f"not in the factory's effective registry: {', '.join(new)}"
    return True, f"Effects names {', '.join(named) or 'no effect type'}; all in the effective registry"


def _inside_envelope(value, plan):
    from . import plans
    env = plan["rules"].get("envelope") if isinstance(plan["rules"].get("envelope"), dict) else {}
    beyond = plans.beyond_envelope(plans.read_envelope(plan["work"]), plan["rows"], env)
    if beyond:
        return False, "; ".join(beyond)
    return True, "the plan's envelope table is inside the factory's envelope"


def _trusted_input(value, plan):
    intakes = [r["trigger"]["intake"] for r in plan["runs"]
               if isinstance(r.get("trigger"), dict) and r["trigger"].get("intake")]
    if not intakes:
        return True, "no intake item behind the plan"
    bad = []
    for iid in dict.fromkeys(intakes):
        p = Path(plan["root"]) / "factories" / plan["factory"] / "intake" / f"{iid}.md"
        if not p.is_file():
            bad.append(f"intake {iid} not found")
            continue
        trust = records.read(p)[0].get("trust")
        if trust != "trusted":
            bad.append(f"intake {iid} is {trust or 'of unknown trust'}")
    if bad:
        return False, "; ".join(bad)
    return True, f"intake {', '.join(dict.fromkeys(intakes))} trusted"


def _reviewer(value, plan):
    if not plan["runs"]:
        return False, f"no run record of the factory names plan {plan['ref']}"
    leads = list(dict.fromkeys(str(r.get("id", "")).rsplit("-", 2)[0] for r in plan["runs"] if r.get("id")))
    reviewers = []
    for r in plan["runs"]:
        for entry in r.get("timeline") or []:
            m = REVIEW_RE.match(str((entry or {}).get("note", "")).strip())
            if m and m["role"] not in reviewers:
                reviewers.append(m["role"])
    if not reviewers:
        return False, f"no run record notes a review in the form {REVIEW_NOTE!r}"
    if len(reviewers) < 2:
        return False, f"only the plan's own reviewer {reviewers[0]} checked it; no fresh reviewer"
    models = {}
    for role in leads + reviewers:
        a = _agent(plan["root"], role)
        if a is None:
            return False, f"{role} isn't in status/agents.json"
        if role in reviewers and a.get("kind") != "reviewer":
            return False, f"{role} is a {a.get('kind')}, not a reviewer, in status/agents.json"
        if not a.get("model"):
            return False, f"{role} has no model in status/agents.json"
        models[role] = a["model"]
    own = reviewers[0]
    taken = {models[r] for r in leads} | {models[own]}
    for fresh in reviewers[1:]:
        if models[fresh] not in taken:
            return True, (f"fresh reviewer {fresh} on {models[fresh]}; lead {', '.join(leads)} on "
                          f"{', '.join(models[r] for r in leads)}, plan reviewer {own} on {models[own]}")
    return False, (f"no fresh reviewer on another model: {', '.join(f'{r} on {models[r]}' for r in reviewers[1:])}; "
                   f"lead on {', '.join(models[r] for r in leads)}, plan reviewer {own} on {models[own]}")


def _plan_only(value, plan):
    return True, f"request {plan['request']} is for: plan"


def _no_product_decision(value, plan):
    found = []
    for block in re.split(r"(?m)^##\s+", plan["decisions"])[1:]:
        head = block.split("\n", 1)[0].strip()
        fields = dict((k.strip().lower(), v.strip()) for k, v in re.findall(r"(?m)^-\s*([a-z_]+):\s*(.*)$", block))
        if fields.get("size", "").lower() == "major":
            found.append(f"{head} is major")
        if fields.get("status", "").lower() == "open":
            found.append(f"{head} is open")
        if fields.get("decided_by", "").lower() == "owner":
            found.append(f"{head} was decided by the owner")
    opened = _section(plan["design"], "Open decisions")
    if opened is not None:
        text = opened.strip()
        if text and not re.match(r"^none\b", text, re.I):
            found.append(f"design.md has open decisions: {text.splitlines()[0][:80]}")
    if found:
        return False, "; ".join(found)
    return True, "decisions.md holds no major, open or owner's decision; design.md has none open"


def _policy_doc(root, path: str) -> bool:
    """A context doc whose front matter kind is policy, matched by a touch (a path or a glob)."""
    ctx_dir = Path(root) / "context"
    if not ctx_dir.is_dir():
        return False
    for p in ctx_dir.rglob("*.md"):
        rel = p.relative_to(root).as_posix()
        if rel == path or fnmatch.fnmatch(rel, path):
            try:
                if records.read(p)[0].get("kind") == "policy":
                    return True
            except Exception:
                return True  # a context doc that can't be read can't be shown not to be policy
    return False


def _no_policy_change(value, plan):
    found = []
    for line in plan["design"].replace("\r\n", "\n").split("\n"):
        m = re.match(r"^#{2,3}\s+(.*)$", line)
        if m and POLICY_WORDS.search(m[1]) and CHANGE_WORDS.search(m[1]):
            found.append(f"design.md heading {m[1].strip()!r}")
    for tid, path in _touch_paths(plan):
        name = path.rstrip("/").split("/")[-1]
        first = path.lstrip("./").split("/")[0]
        if name in POLICY_FILES or first == "rules" or path.startswith("**") or _policy_doc(plan["root"], path):
            found.append(f"{tid} touches {path}")
    if found:
        return False, "; ".join(found)
    return True, "no change to goals, policy, guardrails, roles or limits, and no policy file touched"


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


def _read_request(ctx, request_id: str) -> dict:
    records.check_id(request_id, "request id")
    req_path = Path(ctx.root) / "requests" / f"{request_id}.md"
    if not req_path.is_file():
        raise NotFound(f"no request {request_id}")
    return records.read(req_path)[0]


def check(ctx, rule_id: str, request_id: str) -> dict:
    _need_orchestrator(ctx, "rule check")
    rule, _, _ = read_rule(ctx.root, rule_id)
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
    work = (folder / "work-plan.md").read_text(encoding="utf-8") if (folder / "work-plan.md").is_file() else ""
    fp, store = plans._from_plan(ctx, factory)
    try:
        rows = fp.read_table(work)
    except UsageError:
        rows = []
    scope, _ = getattr(store, "plan_limits", lambda root, f, a: (None, None))(ctx.root, factory, None)
    rules, _ = effective.effective(ctx.root, factory)
    plan = {"root": ctx.root, "factory": factory, "ref": ref, "request": request_id, "rows": rows, "fp": fp,
            "places": list(scope or {}), "work": work, "rules": rules,
            "design": (folder / "design.md").read_text(encoding="utf-8") if (folder / "design.md").is_file() else "",
            "decisions": (folder / "decisions.md").read_text(encoding="utf-8") if (folder / "decisions.md").is_file() else "",
            "runs": _run_records(ctx.root, factory, ref)}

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

def suspend(ctx, rule_id: str, reason: str, source: str) -> dict:
    from . import ledger
    _need_orchestrator(ctx, "rule suspend")
    if not reason or not str(reason).strip():
        raise UsageError("rule suspend needs --reason")
    src = ledger.parse_source(source)  # a bad source stops it before anything is written
    rule, body, path = read_rule(ctx.root, rule_id)
    if rule.get("status") != "active":
        raise Refused(f"{rule_id} is {rule.get('status') or 'without a status'}, not active; only an active rule is suspended")
    fields = dict(rule, status="suspended", written_at=records.now_iso(ctx))
    text = records.join_front_matter(fields, body)
    tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    eid, _ = ledger.append(ctx, "rule", factory=None, source=src, hash=hashing.digest(text),
                           fields={"rule": rule_id, "action": "suspended", "reason": str(reason).strip(),
                                   "short": f"{rule_id} suspended"})
    return {"rule": rule_id, "status": "suspended", "event": eid}


# --------------------------------------------------------------------------
# CLI

def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("rule needs a subcommand: check, suspend")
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
    raise UsageError(f"unknown subcommand: rule {sub}")
