"""Moving an action to auto: streaks of verified runs and the steward's proposal (plan steward-full, T4).

Contract: docs/formats.md, "Moving an action to auto"; docs/cli.md, ``steward run``.

Per factory and action (an effect type), a streak is the action's effects,
oldest first, each counting once its latest check is ``verified``:

- a ``failed``, ``unverifiable`` or ``pending-check`` latest check ends it;
- an undo ends it: a later intent in the same factory whose key fields name
  the effect, ``undoes: <effect id>``;
- an effect with no check yet is passed over while it is the newest; once a
  later effect has a check, the unchecked one ends the streak too;
- an effect closed ``not-done`` never happened and is skipped;
- a demotion (an applied change whose diff moves the action from ``auto`` to
  ``approval`` or drops it) or a declined proposal (the proposal request
  ``withdrawn``, or answered with the decline, ``rejected``) starts it again
  from the next effect;
- only runs checked within ``auto_after.days`` count.

When the count reaches ``auto_after.runs``, ``propose`` writes one
``ask-orchestrator`` request, topic ``propose auto: <factory> <action>``,
once per streak. It never changes rules and never writes a change file:
the orchestrator raises it to the owner as a change card, and only the
owner's approval of that change moves the action.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from . import NsError, ledger, records

CHECK_KINDS = ("verified", "failed", "unverifiable", "pending-check")
ENDS = ("failed", "unverifiable", "pending-check")
CLOSED = ("answer", "withdrawn", "expired")
DEFAULT = {"runs": 10, "days": 30}
TOPIC = "propose auto: {factory} {action}"


def _t(value):
    return records.parse_time(value) if value else None


def settings(rules: dict) -> dict:
    """The factory's auto_after in force (rules from the config reader), over the schema's default."""
    got = rules.get("auto_after") if isinstance(rules.get("auto_after"), dict) else {}
    return {k: int(got.get(k) or DEFAULT[k]) for k in DEFAULT}


NONE = "(none)"  # how apply.py writes a value that isn't there


def _diff_value(text: str):
    """(value, rest) for one side of a diff line as apply.py writes it: JSON, or ``(none)``."""
    if text.startswith(NONE):
        return None, text[len(NONE):]
    value, end = json.JSONDecoder().raw_decode(text)
    return value, text[end:]


def moved_off_auto(diff: str) -> list[tuple[str, str]]:
    """(factory, action) pairs a change's diff moves from ``auto`` to ``approval`` or drops.

    Reads the lines ``apply.diff_text`` writes, ``factories.<f>.actions.<a>: <before> -> <after>``,
    each side a JSON value or ``(none)``; a missing action counts as ``approval`` (docs/config.md)."""
    out = []
    for line in str(diff or "").splitlines():
        key, sep, rest = line.partition(": ")
        parts = key.split(".")
        if not sep or len(parts) != 4 or parts[0] != "factories" or parts[2] != "actions":
            continue
        try:
            before, rest = _diff_value(rest)
            if not rest.startswith(" -> "):
                continue
            after, rest = _diff_value(rest[4:])
        except ValueError:
            continue
        if not rest.strip() and before == "auto" and after in ("approval", None):
            out.append((parts[1], parts[3]))
    return out


def _demotions(root: Path, events: list) -> dict:
    """(factory, action) -> [times]: applied changes that move the action off auto."""
    out = {}
    for e in events:
        if e.get("kind") != "change" or not e.get("change"):
            continue
        path = records.find_by_id(root, str(e["change"]))
        if path is None:
            continue
        try:
            fields, _ = records.read(path)
        except NsError:
            continue
        for pair in moved_off_auto(fields.get("diff")):
            out.setdefault(pair, []).append(_t(e.get("written_at")))
    return out


def _requests(root: Path) -> dict:
    """topic -> [request fields], the steward's propose-auto requests."""
    out = {}
    base = Path(root) / "requests"
    for p in sorted(base.glob("*.md")) if base.is_dir() else []:
        try:
            fields, _ = records.read(p)
        except NsError:
            continue
        if str(fields.get("topic") or "").startswith("propose auto: "):
            out.setdefault(fields["topic"], []).append(fields)
    return out


def _declined(answer) -> bool:
    text = str(answer or "").strip()
    return text == "rejected" or text.startswith("rejected:")


def _declines(events: list, requests: dict) -> dict:
    """topic -> [times] a proposal was declined: withdrawn, or answered with the decline."""
    by_id = {r.get("id"): topic for topic, rs in requests.items() for r in rs}
    out = {}
    for e in events:
        topic = by_id.get(e.get("request"))
        if topic and (e.get("kind") == "withdrawn" or (e.get("kind") == "answer" and _declined(e.get("answer")))):
            out.setdefault(topic, []).append(_t(e.get("written_at")))
    return out


def streaks(ctx, days_of=lambda factory: DEFAULT["days"]) -> dict:
    """(factory, action) -> {runs, since, effects, checks, started}: the streak in force now.

    ``days_of(factory)`` gives the window in days. ``since`` is when the streak's oldest counted
    run was checked; ``started`` when its oldest run was checked, counted or not (it names the
    streak, so a window sliding forward doesn't make it a new one); ``effects`` and ``checks``
    are the ids of its counted intents and verified events."""
    root = Path(ctx.root)
    events = ledger.events(root)
    intents, latest, not_done, undone = [], {}, set(), set()
    for e in events:
        kind = e.get("kind")
        if kind == "intent":
            intents.append(e)
            target = (e.get("key_fields") or {}).get("undoes") if isinstance(e.get("key_fields"), dict) else None
            if target:
                undone.add((e.get("factory"), str(target)))
        elif kind in CHECK_KINDS:
            latest[e.get("effect_id")] = e
        elif kind == "not-done":
            not_done.add(e.get("effect_id"))
    resets = _demotions(root, events)
    for topic, times in _declines(events, _requests(root)).items():
        factory, _, action = topic[len("propose auto: "):].partition(" ")
        resets.setdefault((factory, action), []).extend(times)

    rows = {}
    for e in sorted(intents, key=lambda x: str(x.get("written_at"))):
        if e.get("factory") and e.get("effect_type"):
            rows.setdefault((e["factory"], e["effect_type"]), []).append(e)
    out = {}
    for (factory, action), row in sorted(rows.items()):
        times = [t for t in resets.get((factory, action), []) if t]
        start = max(times) if times else None
        streak, held = [], False
        for e in row:
            eid = e.get("effect_id") or e.get("id")
            if eid in not_done or (start and _t(e.get("written_at")) <= start):
                continue
            check = latest.get(eid)
            if (factory, str(eid)) in undone:
                streak, held = [], False
                continue
            if check is None:
                held = True
                continue
            if held:
                streak, held = [], False
            if check.get("kind") == "verified":
                streak.append((e, check))
            else:
                streak = []
        cutoff = ctx.now - timedelta(days=days_of(factory))
        counted = [(e, c) for e, c in streak if _t(c.get("written_at")) and _t(c["written_at"]) >= cutoff]
        # A run in a row: an older run before the window breaks nothing, but only the recent tail counts.
        out[(factory, action)] = {
            "runs": len(counted),
            "since": counted[0][1].get("written_at") if counted else None,
            "effects": [e.get("effect_id") or e.get("id") for e, _ in counted],
            "checks": [c.get("id") for _, c in counted],
            "started": streak[0][1].get("written_at") if streak else None,
        }
    return out


def counts(ctx, days_of=lambda factory: DEFAULT["days"]) -> dict:
    """``counts_per_action`` for the steward report: ``{"<factory>:<action>": runs}``."""
    return {f"{f}:{a}": s["runs"] for (f, a), s in streaks(ctx, days_of).items()}


def _eligible(rules: dict, action: str) -> bool:
    """Not already auto, and the registry entry allows auto: not never_auto, verifiable, with an undo."""
    if (rules.get("actions") or {}).get(action) == "auto":
        return False
    entry = (rules.get("effects") or {}).get(action)
    if not isinstance(entry, dict):
        return False
    return not entry.get("never_auto") and entry.get("verifiable") is not False and entry.get("undo") is not None


def propose(ctx, rules_of, streaks_=None) -> list:
    """Write one propose-auto request per streak that reached its factory's auto_after.

    ``rules_of(factory)`` is the factory's rules in force. A streak already proposed (a request with
    the topic written after the streak started) or with an open proposal is skipped.
    Returns the ``auto_proposals`` entries for this run."""
    root = Path(ctx.root)
    found = streaks_ if streaks_ is not None else streaks(ctx, lambda f: settings(rules_of(f))["days"])
    asked = _requests(root)
    closed = {e.get("request") for e in ledger.events(root, kind=CLOSED)}
    out = []
    for (factory, action), s in sorted(found.items()):
        if not s["runs"]:
            continue
        rules = rules_of(factory)
        need = settings(rules)
        if s["runs"] < need["runs"] or not _eligible(rules, action):
            continue
        topic = TOPIC.format(factory=factory, action=action)
        first = records.parse_time(s["started"] or s["since"])
        earlier = asked.get(topic) or []
        if any(r.get("id") not in closed or (_t(r.get("written_at")) and _t(r["written_at"]) >= first)
               for r in earlier):
            continue  # an open proposal, or this streak was proposed already
        fields = {
            "short": f"Propose auto: {action}"[:40],
            "kind": "ask-orchestrator",
            "factory": factory,
            "topic": topic,
            "question": (f"propose auto: {factory} {action}: {s['runs']} verified runs in a row since {s['since']} "
                         f"(auto_after {need['runs']} in {need['days']} days), no undo. Raise it to the owner as a "
                         f"/factory change card moving {action} to auto; only the owner's approval moves it. "
                         f"(evidence: effects {', '.join(map(str, s['effects']))}; "
                         f"checks {', '.join(map(str, s['checks']))})"),
            "why": "The action's streak of verified runs reached the factory's auto_after.",
            "urgency": "whenever",
            "deadline": None,
            "safe_default": "none",
            "blocks": [],
        }
        written = records.write_record(ctx, "request", fields)
        out.append({"factory": factory, "action": action, "runs": s["runs"], "since": s["since"],
                    "request": written["id"]})
    return out
