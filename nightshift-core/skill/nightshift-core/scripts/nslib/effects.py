"""The generic steps every outside effect goes through (``ns.py effect``).

An effect is anything that changes the world beyond a draft: a merge, a
deploy, a post, an email. Every effect type is one entry in the effect
registry, and every effect moves through the same ledger events, whatever
the factory or the service behind it (spec, "Outside effects: checked and
logged"; docs/cli.md, "effect"):

1. ``intent``: written before the call, after the pre-check passes. All later
   steps share its id as ``effect_id``.
2. ``done`` (an agent acted) or ``done-by-owner`` (the owner did it by hand),
   with raw evidence.
3. A check by someone who didn't act: ``verified``, ``failed``,
   ``unverifiable``, or ``pending-check`` with ``next_check_at``.

An intent that never got a result is closed instead by ``not-done``: the
adapter's search is certain the effect never happened (``effect recover``),
or the owner says so and the orchestrator records it citing the owner's card
or message (``effect not-done``). A new intent with the same key may then go
ahead; while an intent is open, a new one with its key exits 5.

Everything here is read from the registry entry in the factory's effective
rules (``nslib.effective``), never from the effect's name, so a new kind of
work needs a registry entry, not code.

Adapter hooks
-------------
An effect whose entry has ``through: {role: <service role>}`` is carried out
through that role's adapter (``adapters/<role>/<name>/adapter.py``, the name
from the factory's tool for that role, else ``services`` in nightshift.yaml).
The adapter plugs in only these three functions, all optional:

``effect_pre_check(effect_type, key, intent) -> list[str]``
    Reasons the effect must not go ahead now (empty list = pass). Runs at
    intent time, after the generic checks.
``effect_search(operation, key, intent) -> dict``
    Finds an effect by its key after a crash. ``operation`` is the entry's
    ``search``. Returns ``{"found": True, "evidence": {...}}``,
    ``{"found": False, "evidence": {...}}`` when it is certain the effect
    never happened, or ``{"found": None}`` when it can't tell.
``effect_check(effect_type, key, intent, done) -> dict``
    A suggested check result, ``{"result": ..., "evidence": {...}}``, for the
    checking agent to record with ``effect check``. Library use only
    (:func:`suggest_check`); the CLI records what the checker states.

``key`` is the dict of key fields (plus any extra context such as ``repo``)
and ``intent`` the intent event's fields. Hooks raise ``OutsideFailure`` on a
failed outside call. They never act; acting stays with the agent, between
the intent and the done.

Cost: each step reads the ledger through ``ledger.events``, so ``open``
grows with the ledger squared. Fine at the core's size; pass one event list
through if it ever shows.

What the script can and can't confirm
-------------------------------------
The script can't read chat. "The approval's author is confirmed from its
cited source" is checked here as far as files allow: the approval event was
written by the orchestrator (the only writer of approvals), is approved by
the owner, cites a source that can be opened again (a card or message id,
or a PR with its commit), and isn't withdrawn or expired. What binds an
approval to an effect is its hash: a single-hash approval covers whatever
effect applies exactly that content; an approval with ``hashes`` covers each
listed effect type only with its own hash. Reading that
source by id is the orchestrator's step when it writes the approval, and the
steward re-checks every cited source daily (T13). The intent copies the
approval's source so either check can find it.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import NeedsOwner, NotEnabled, NotFound, NsError, Refused, UsageError
from . import adapters as _adapters
from . import announce as _announce
from . import effective as _effective
from . import ledger as _ledger
from . import records as _records

RESULT_KINDS = ("done", "done-by-owner")
CLOSED_KINDS = RESULT_KINDS + ("not-done",)
CHECK_KINDS = ("verified", "failed", "unverifiable", "pending-check")
FINAL_CHECKS = ("verified", "failed", "unverifiable")
APPROVAL_FOR = ("effect", "merge", "plan")
SOURCE_KINDS_FOR_OWNER = ("card", "message", "pr")
SOURCE_KINDS_FOR_APPROVAL = ("tap",) + SOURCE_KINDS_FOR_OWNER  # a card approval cites its tap
SOURCE_KINDS_FOR_ANSWER = ("card", "message")



class Frozen(Refused):
    """An active announcement holds this effect type for this intent (a freeze): exit 3."""

    name = "frozen"


def freeze_holding(root, now, effect_type, factory, role):
    """The active announcement that holds ``effect_type`` for an intent of ``factory`` written
    by ``role``, else None. A freeze holds exactly the types it names: nothing else, such as an
    extra key field, plays a part (plan announcements, decision D6)."""
    who = {"factory": factory, "role": role}
    for ann in _announce.all_announcements(root, now):
        if ann["state"] == "active" and effect_type in (ann.get("holds") or []) and _announce.is_for(ann, who):
            return ann
    return None


ROLLBACK = "rollback_previous"


def _holds_after_rollback(ctx, factory) -> bool:
    """Whether the factory's host adapter declares hold_after_rollback; False when it can't be read.
    A host adapter is reached through the relay, so its folder may hold only its manifest."""
    try:
        name = _adapters.name_for(ctx, "host", factory)
    except NsError:
        return False
    folder = next((d / name for d in _adapters.search_dirs("host") if (d / name / "adapter.yaml").is_file()), None)
    caps = _adapters.manifest(folder).get("capabilities") if folder else None
    return (caps or {}).get("hold_after_rollback") is True


def rollback_holding(ctx, rules: dict, effect_type: str, factory) -> dict | None:
    """The rollback that freezes ``effect_type`` for an intent of ``factory``, else None.

    With hold_after_rollback, a merge or deploy effect (a type whose release_kind is deploy) on a target
    of the factory is frozen from a rollback_previous done (or done-by-owner) for that target until a
    later done of the effect that ends it (the rollback's undo, promote). The freeze is in the ledger,
    not in an announcement, so a merge before the announcement is held too. It never holds the
    rollback itself, nor the effect that ends it."""
    effects_ = rules.get("effects") or {}
    ends = ((effects_.get(ROLLBACK) or {}).get("undo") or {}).get("effect")
    if effect_type in (ROLLBACK, ends) or (effects_.get(effect_type) or {}).get("release_kind") != "deploy":
        return None
    targets = {t.get("name") for t in rules.get("targets") or [] if isinstance(t, dict) and t.get("name")}
    if not targets:
        return None
    evs = _events(ctx.root)
    intents = {e.get("id"): e for e in evs if e.get("kind") == "intent"}
    last = {}  # target -> (rollback done or None, its intent)
    for e in evs:
        if e.get("kind") not in ("done", "done-by-owner") or e.get("effect_type") not in (ROLLBACK, ends):
            continue
        i = intents.get(e.get("effect_id")) or {}
        target = (i.get("key_fields") or {}).get("target")
        if target in targets:
            last[target] = (e if e.get("effect_type") == ROLLBACK else None, i)
    for target in sorted(last):
        done, i = last[target]
        if done is not None and _holds_after_rollback(ctx, i.get("factory")):
            return {"rollback": done["id"], "target": target}
    return None


# --------------------------------------------------------------------------
# Small helpers


def _now(ctx) -> datetime:
    now = getattr(ctx, "now", None) or datetime.now(timezone.utc)
    if isinstance(now, str):
        now = _parse_time(now)
    return now.astimezone(timezone.utc)


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value: str) -> datetime:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise UsageError(f"not an ISO 8601 time: {value!r}") from None
    if when.tzinfo is None:
        raise UsageError(f"time needs Z or an offset: {value!r}")
    return when


def _role(ctx) -> str:
    role = getattr(ctx, "role", None)
    if not role:
        raise UsageError("--role is required for effect steps")
    return role


def _check_hash(value: str, what: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise UsageError(f"{what} must be 64 lower-case hex characters")
    return value


def parse_key(text: str, fields: list[str]) -> tuple[dict, str]:
    """Parse ``--key`` into (key dict, ``effect_key`` string).

    ``--key`` is a JSON object or ``name=value,name=value``. Every field the
    registry entry lists in ``key`` must be there; other fields are kept as
    context and passed to the adapter. ``effect_key`` is the key fields only,
    in registry order: ``repo=app;pr=42;head_commit=9f8e7d6``.
    """
    text = (text or "").strip()
    if text.startswith("{"):
        try:
            key = json.loads(text)
        except ValueError as exc:
            raise UsageError(f"--key is not valid JSON: {exc}") from None
        if not isinstance(key, dict):
            raise UsageError("--key must be an object")
    else:
        key = {}
        for part in filter(None, (p.strip() for p in text.split(","))):
            name, sep, value = part.partition("=")
            if not sep or not name.strip():
                raise UsageError(f"--key part {part!r} is not name=value")
            value = value.strip()
            key[name.strip()] = int(value) if re.fullmatch(r"-?\d+", value) else value
    missing = [f for f in fields if f not in key or key[f] in (None, "")]
    if missing:
        raise UsageError(f"--key misses {', '.join(missing)} (the registry key is {fields})")
    for f in fields:
        if any(c in str(key[f]) for c in ";\n"):
            raise UsageError(f"key field {f} may not contain ';' or a newline")
    return key, ";".join(f"{f}={key[f]}" for f in fields)


def parse_source(text: str) -> dict:
    """Parse a source given on the command line into the formats.md object.

    ``card:<id>``, ``message:<id>``, ``ledger:<id>``, ``file:<path>``,
    ``url:<url>``, or ``pr:<number>@<commit>``.
    """
    kind, sep, rest = (text or "").partition(":")
    if not sep or not rest:
        raise UsageError(f"source {text!r} must be <kind>:<value>")
    if kind == "pr":
        m = re.fullmatch(r"(\d+)@([0-9a-f]{7,64})", rest)
        if not m:
            raise UsageError("a pr source is pr:<number>@<commit>")
        return {"kind": "pr", "pr": int(m[1]), "commit": m[2]}
    if kind == "url":
        return {"kind": "url", "url": rest}
    if kind in ("card", "message", "ledger", "file", "schedule", "relay"):
        return {"kind": kind, "id": rest}
    raise UsageError(f"unknown source kind {kind!r}")


# --------------------------------------------------------------------------
# Reading the ledger and the rules


def _rules(root, factory):
    return _effective.effective(root, factory)


def _entry(rules: dict, effect_type: str) -> dict:
    entry = (rules.get("effects") or {}).get(effect_type)
    if entry is None:
        raise Refused(f"effect type {effect_type!r} is not in this factory's registry")
    return entry


def _events(root, **filters) -> list[dict]:
    return _ledger.events(root, **filters)


def _event_by_id(root, event_id: str, kind: str | tuple) -> dict:
    kinds = (kind,) if isinstance(kind, str) else kind
    for ev in _events(root):
        if ev.get("id") == event_id:
            if ev.get("kind") not in kinds:
                raise Refused(f"{event_id} is a {ev.get('kind')} event, not {' or '.join(kinds)}")
            return ev
    raise NotFound(f"no ledger event {event_id}")


def effect_state(root, effect_id: str) -> dict:
    """Everything the ledger holds for one effect: its intent, result and checks."""
    intent = _event_by_id(root, effect_id, "intent")
    steps = [e for e in _events(root, effect=effect_id) if e.get("id") != effect_id]
    result = next((e for e in steps if e.get("kind") in CLOSED_KINDS), None)
    checks = [e for e in steps if e.get("kind") in CHECK_KINDS]
    return {
        "intent": intent,
        "result": result,
        "checks": checks,
        "last_check": checks[-1] if checks else None,
    }


def _role_kind(root, rules: dict, role: str) -> str | None:
    """The generic kind of a named role: agents.json first, then the factory's agents."""
    if role in ("orchestrator", "steward", "validator", "triage"):
        return role
    path = Path(root) / "status" / "agents.json"
    if path.is_file():
        try:
            for a in json.loads(path.read_text("utf-8")).get("agents", []):
                if a.get("role") == role and a.get("kind"):
                    return a["kind"]
        except ValueError:
            pass
    agents = rules.get("agents") or {}
    for name in (role, re.sub(r"-\d+$", "", role)):
        if isinstance(agents.get(name), dict) and agents[name].get("kind"):
            return agents[name]["kind"]
    return None


# --------------------------------------------------------------------------
# Adapters


RELAY_ROLES = ("host",)  # service roles agents reach only through the relay (docs/adapters.md, "host")


def _manifest_only(service_role: str, name: str) -> bool:
    """The adapter is installed as a manifest, and no search folder has its adapter.py."""
    folders = [d / name for d in _adapters.search_dirs(service_role)]
    return (any((f / "adapter.yaml").is_file() for f in folders)
            and not any((f / "adapter.py").is_file() for f in folders))


def load_adapter(ctx, factory, entry: dict):
    """The adapter module behind an entry's ``through.role``, through the one loader (nslib.adapters).

    None when the effect has no service role (done by hand, or through a
    connector) or no adapter is chosen for the role, and for a host adapter
    that holds only its manifest: it is reached through the relay, so it has
    no hooks. Any other chosen adapter that isn't installed, or has no
    adapter.py, exits 9, so no role silently loses its hooks.
    """
    service_role = (entry.get("through") or {}).get("role")
    if not service_role:
        return None
    try:
        name = _adapters.name_for(ctx, service_role, factory)
    except NotEnabled:
        return None  # none chosen: no hooks
    if service_role in RELAY_ROLES and _manifest_only(service_role, name):
        return None
    return _adapters.load(_adapters.find(service_role, name))


def _search(ctx, entry: dict, intent: dict) -> dict:
    """Ask the adapter's search hook for an earlier intent's key. found: True, False or None."""
    op = entry.get("search")
    if not op:
        return {"found": None, "why": "this effect type can't be searched for"}
    adapter = load_adapter(ctx, intent.get("factory"), entry)
    hook = getattr(adapter, "effect_search", None) if adapter else None
    if hook is None:
        return {"found": None, "why": "no adapter with a search hook for this effect"}
    answer = hook(op, dict(intent.get("key_fields") or {}), dict(intent)) or {}
    found = answer.get("found")
    if found not in (True, False):
        found = None
    return {"found": found, "evidence": answer.get("evidence") or {}, "why": answer.get("why")}


def _write(ctx, kind: str, *, factory, source: dict, hash: str, fields: dict, body: str = ""):
    return _ledger.append(ctx, kind, factory=factory, source=source, hash=hash, fields=fields, body=body)


def _effect_fields(intent: dict) -> dict:
    return {k: intent[k] for k in ("effect_type", "effect_key", "effect_id")}


# --------------------------------------------------------------------------
# intent


def _approval_reasons(root, approval_id: str, factory, effect_type: str, content_hash: str):
    reasons = []
    try:
        approval = _event_by_id(root, approval_id, "approval")
    except (NotFound, Refused) as exc:
        return [str(exc)], None
    if approval.get("role") != "orchestrator":
        reasons.append("the approval was not written by the orchestrator")
    if approval.get("approved_by") != "owner":
        reasons.append(
            f"approved by {approval.get('approved_by')!r}; only the owner's approvals count in the core"
        )
    if approval.get("for") not in APPROVAL_FOR:
        reasons.append(f"approval is for {approval.get('for')!r}, not an effect, merge or plan")
    if approval.get("factory") not in (None, factory):
        reasons.append(f"approval is for factory {approval.get('factory')!r}")
    source = approval.get("source") or {}
    if source.get("kind") not in SOURCE_KINDS_FOR_APPROVAL:
        reasons.append("the approval cites no card, message or PR from the owner, nor their tap on a card")
    elif source.get("kind") == "pr" and not (source.get("pr") and source.get("commit")):
        reasons.append("the approval's PR source has no number and commit")
    elif source.get("kind") != "pr" and not source.get("id"):
        reasons.append("the approval's source has no id")
    covered = approval.get("hash") == content_hash or any(
        h.get("hash") == content_hash and h.get("effect") == effect_type
        for h in approval.get("hashes") or []
        if isinstance(h, dict)
    )
    if not covered:
        reasons.append("the approval does not cover this content hash")
    request = approval.get("request")
    for ev in _events(root, request=request) if request else []:
        if ev.get("kind") in ("withdrawn", "expired"):
            reasons.append(f"the request behind the approval was {ev['kind']} ({ev['id']})")
    return reasons, approval


def intent(
    ctx,
    effect_type: str,
    *,
    factory: str,
    key: str,
    content_hash: str,
    approval: str | None = None,
    auto: str | None = None,
    source: str | None = None,
) -> dict:
    """Run the pre-check and write the intent. Returns the result fields."""
    root, role = ctx.root, _role(ctx)
    _check_hash(content_hash, "--content-hash")
    if (approval is None) == (auto is None):
        raise UsageError("give exactly one of --approval or --auto")
    rules, policy_hash = _rules(root, factory)
    entry = _entry(rules, effect_type)
    key_fields, effect_key = parse_key(key, list(entry.get("key") or []))

    reasons = []
    # Who may carry it out. The orchestrator writes the intent for an owner step.
    kind = _role_kind(root, rules, role)
    who = list((entry.get("executor") or {}).get("who") or [])
    if kind == "orchestrator" and "owner" in who:
        executor = "owner"
    elif kind in who:
        executor = kind
    else:
        executor = None
        reasons.append(f"role {role} (kind {kind or 'unknown'}) may not carry out {effect_type}; allowed: {who}")

    # What it relies on: the owner's approval, or the policy that lists it as auto.
    fields = {}
    if approval is not None:
        more, approval_event = _approval_reasons(root, approval, factory, effect_type, content_hash)
        reasons += more
        fields["approval"] = approval
        if approval_event is not None:
            fields["approval_source"] = approval_event.get("source")
    else:
        _check_hash(auto, "--auto")
        if auto != policy_hash:
            reasons.append("--auto names a policy hash that is not the one in force")
        if (rules.get("actions") or {}).get(effect_type, "approval") != "auto":
            reasons.append(f"{effect_type} is not an auto action in this factory's rules")
        if entry.get("never_auto"):
            reasons.append(f"{effect_type} is never auto")
        if entry.get("verifiable") is False or entry.get("undo") is None:
            reasons.append(f"{effect_type} has no undo or can't be verified, so it is never auto")
        fields["auto_policy"] = auto

    # The generic checks come first: nothing is searched or written for a caller that fails them.
    if reasons:
        err = Refused("pre-check failed: " + "; ".join(reasons))
        err.result = {"reasons": reasons}
        raise err

    # A freeze holds the type: nothing is searched or recorded, so it can be tried again later.
    frozen = freeze_holding(root, _now(ctx), effect_type, factory, role)
    if frozen is not None:
        err = Frozen(f"{effect_type} is held by announcement {frozen['id']} until {frozen['expires_at']}")
        err.result = {"announcement": frozen["id"], "expires_at": frozen["expires_at"]}
        raise err
    # A rollback on a host that holds deploys freezes merges and deploys on its target until a promote.
    held = rollback_holding(ctx, rules, effect_type, factory)
    if held is not None:
        err = Frozen(f"{effect_type} is frozen on target {held['target']} by rollback {held['rollback']} "
                     "until a promote is done")
        err.result = dict(held)
        raise err

    # An earlier intent with the same key: done already, or open (a crash before the log).
    for ev in _events(root, kind="intent", factory=factory):
        if ev.get("effect_type") != effect_type or ev.get("effect_key") != effect_key:
            continue
        result = effect_state(root, ev["id"])["result"]
        if result is None:
            err = NeedsOwner(f"intent {ev['id']} with this key has no result; run `effect recover` first")
            err.result = {"open_intent": ev["id"]}
            raise err
        if result["kind"] != "not-done":
            raise Refused(f"this effect was already done ({ev['id']}); a new effect needs a new key")

    adapter = load_adapter(ctx, factory, entry)
    hook = getattr(adapter, "effect_pre_check", None) if adapter else None
    if hook is not None:
        reasons = [f"adapter: {r}" for r in hook(effect_type, dict(key_fields), {
            "effect_type": effect_type, "factory": factory, "hash": content_hash, **fields,
        }) or []]
        if reasons:
            err = Refused("pre-check failed: " + "; ".join(reasons))
            err.result = {"reasons": reasons}
            raise err

    if source:
        src = parse_source(source)
    elif fields.get("approval"):
        src = {"kind": "ledger", "id": fields["approval"]}
    else:
        src = {"kind": "file", "id": f"factories/{factory}/POLICY.md" if factory else "nightshift.yaml"}
    fields.update(
        {
            "effect_type": effect_type,
            "effect_key": effect_key,
            "key_fields": key_fields,
            "executor": executor,
            "pre_check": [c.get("id") for c in entry.get("pre_check") or []],
            "policy_hash": policy_hash,
        }
    )
    # effect_id is the intent's own id: ledger.append fills it for an intent.
    event_id, path = _write(ctx, "intent", factory=factory, source=src, hash=content_hash, fields=fields)
    return {"intent": event_id, "path": str(path), "policy_hash": policy_hash, "effect_key": effect_key}


# --------------------------------------------------------------------------
# done and done-by-owner


def _open_intent(root, intent_id: str) -> dict:
    state = effect_state(root, intent_id)
    if state["result"] is not None:
        raise Refused(f"{intent_id} already has a result ({state['result']['id']})")
    return state["intent"]


def _evidence(fields: dict) -> dict:
    ev = dict(fields.get("evidence") or {}) if isinstance(fields.get("evidence"), dict) else {}
    ev.update({k: v for k, v in fields.items() if k != "evidence"})
    if not ev:
        raise UsageError("evidence needs at least one field (object_id, url, status_code, content_hash, note)")
    if "content_hash" in ev:
        _check_hash(ev["content_hash"], "evidence content_hash")
    return ev


def done(ctx, intent_id: str, evidence: dict) -> dict:
    """The agent that wrote the intent records what it did, with raw evidence."""
    role = _role(ctx)
    it = _open_intent(ctx.root, intent_id)
    if it.get("role") != role:
        raise Refused(f"only {it.get('role')}, which wrote the intent, records its done")
    if it.get("executor") == "owner":
        raise Refused("the owner carries out this effect; record it with done-by-owner")
    ev = _evidence(evidence)
    if "task" in ev and not TASK_ID.match(str(ev["task"])):
        raise UsageError("evidence task must be a task id, <plan>/v<N>/T<n>")
    src = {"kind": "url", "url": ev["url"]} if ev.get("url") else {"kind": "ledger", "id": intent_id}
    matches = ev.get("content_hash", it["hash"]) == it["hash"]
    event_id, path = _write(
        ctx, "done", factory=it.get("factory"), source=src, hash=ev.get("content_hash") or it["hash"],
        fields={**_effect_fields(it), "evidence": ev, "content_matches": matches,
                "policy_hash": it.get("policy_hash")},
    )
    out = {"event": event_id, "path": str(path), "content_matches": matches}
    if not str(ev.get("short") or "").strip() and _is_merge(ctx.root, it):
        out["warning"] = ("this merge has no short: the daily report shows it as its PR number only; "
                          "set short to what changed in plain words and the PR number on the next merge")
    return out


TASK_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*/v[0-9]+/T[0-9]+(?:\.[0-9]+)*$")  # common.json task_id


def _is_merge(root, intent: dict) -> bool:
    """Is the intent's registry entry a merge (its executor's operation)? False when unsure."""
    try:
        entry = (_rules(root, intent.get("factory"))[0].get("effects") or {}).get(intent.get("effect_type")) or {}
    except NsError:
        return False
    return (entry.get("executor") or {}).get("operation") == "merge"


def done_by_owner(ctx, intent_id: str, source: str, evidence: dict) -> dict:
    """The orchestrator records a step the owner did by hand, citing the owner's own message or card."""
    root = ctx.root
    if _role(ctx) != "orchestrator":
        raise Refused("only the orchestrator records done-by-owner, after reading the owner's source by id")
    it = _open_intent(root, intent_id)
    src = parse_source(source)
    if src["kind"] not in SOURCE_KINDS_FOR_OWNER:
        raise UsageError("done-by-owner cites the owner's card, message or PR")
    ev = _evidence(evidence) if evidence else {"note": "done by the owner"}
    matches = ev.get("content_hash", it["hash"]) == it["hash"]
    event_id, path = _write(
        ctx, "done-by-owner", factory=it.get("factory"), source=src, hash=ev.get("content_hash") or it["hash"],
        fields={**_effect_fields(it), "evidence": ev, "content_matches": matches,
                "policy_hash": it.get("policy_hash")},
    )
    return {"event": event_id, "path": str(path), "content_matches": matches}


def not_done(ctx, intent_id: str, source: str, evidence: dict) -> dict:
    """The owner says an open intent's effect never happened; the orchestrator records it.

    For an effect that can't be searched for (by hand, through a connector),
    this is the only way to close its intent, so a new intent with the same
    key can go ahead. The orchestrator reads the owner's card or message by
    id first, and cites it.
    """
    if _role(ctx) != "orchestrator":
        raise Refused("only the orchestrator records not-done, citing the owner's card or message")
    it = _open_intent(ctx.root, intent_id)
    src = parse_source(source)
    if src["kind"] not in SOURCE_KINDS_FOR_ANSWER:
        raise UsageError("not-done cites the owner's card or message")
    ev = _evidence(evidence) if evidence else {"note": "the owner says it never happened"}
    event_id, path = _write(
        ctx, "not-done", factory=it.get("factory"), source=src, hash=it["hash"],
        fields={**_effect_fields(it), "evidence": ev, "policy_hash": it.get("policy_hash")},
    )
    return {"event": event_id, "path": str(path)}


# --------------------------------------------------------------------------
# check


def check(ctx, intent_id: str, result: str, evidence: dict, next_check_at: str | None = None,
          source: str | None = None) -> dict:
    """Record a check by someone who didn't carry the effect out."""
    root, role = ctx.root, _role(ctx)
    if result not in CHECK_KINDS:
        raise UsageError(f"--result is one of {', '.join(CHECK_KINDS)}")
    state = effect_state(root, intent_id)
    it, res = state["intent"], state["result"]
    if res is None:
        raise Refused(f"{intent_id} has no done event yet; there is nothing to check")
    if res["kind"] == "not-done":
        raise Refused(f"{intent_id} never happened ({res['id']}); there is nothing to check")
    if state["last_check"] is not None and state["last_check"]["kind"] in FINAL_CHECKS:
        raise Refused(f"{intent_id} was already checked: {state['last_check']['kind']} ({state['last_check']['id']})")
    # Who carried it out: the intent's writer, and the done's writer, except that a
    # recovered done names the actor in acted_by (whoever ran recover only recorded it,
    # so a reviewer that recovers may still be the checker).
    actors = {it.get("role")}
    if res.get("kind") == "done":
        actors.add(res.get("acted_by") if res.get("recovered") else res.get("role"))
    if role in actors:
        raise Refused(f"{role} carried out this effect, so it may not check it")
    rules, policy_hash = _rules(root, it.get("factory"))
    entry = _entry(rules, it["effect_type"])
    kind = _role_kind(root, rules, role)
    if entry.get("checker") and kind != entry["checker"]:
        raise Refused(f"{it['effect_type']} is checked by a {entry['checker']}; {role} is a {kind or 'role of unknown kind'}")
    fields = {**_effect_fields(it), "checker": role, "evidence": _evidence(evidence)}
    if result == "pending-check":
        if not next_check_at:
            raise UsageError("pending-check needs --next-check-at")
        when = _parse_time(next_check_at)
        if when <= _now(ctx):
            raise UsageError("--next-check-at must be in the future")
        fields["next_check_at"] = _iso(when)
    elif next_check_at:
        raise UsageError("--next-check-at goes only with pending-check")
    ev = fields["evidence"]
    if result == "verified" and (res.get("content_matches") is False or res.get("hash") != it["hash"]):
        raise Refused("the content applied is not the content approved, so it can't be verified")
    if source:
        src = parse_source(source)
    elif ev.get("url"):
        src = {"kind": "url", "url": ev["url"]}
    else:
        src = {"kind": "ledger", "id": res["id"]}
    event_id, path = _write(ctx, result, factory=it.get("factory"), source=src,
                            hash=ev.get("content_hash") or res["hash"],
                            fields={**fields, "policy_hash": policy_hash})
    out = {"event": event_id, "path": str(path)}
    if result == "failed":
        # A failed check moves the action back to approval at once (spec, "Moving back").
        auto_now = (rules.get("actions") or {}).get(it["effect_type"], "approval") == "auto"
        out["move_back"] = it["effect_type"] if auto_now else None
        out["urgency"] = "now"
    return out


def suggest_check(ctx, intent_id: str) -> dict | None:
    """Ask the adapter's check hook for a suggested result. None if there is no hook."""
    root = ctx.root
    state = effect_state(root, intent_id)
    if state["result"] is None or state["result"]["kind"] == "not-done":
        raise Refused(f"{intent_id} has no done event")
    it = state["intent"]
    rules, _ = _rules(root, it.get("factory"))
    entry = _entry(rules, it["effect_type"])
    adapter = load_adapter(ctx, it.get("factory"), entry)
    hook = getattr(adapter, "effect_check", None) if adapter else None
    if hook is None:
        return None
    return hook(it["effect_type"], dict(it.get("key_fields") or {}), dict(it), dict(state["result"]))


# --------------------------------------------------------------------------
# recover and open


def recover(ctx, intent_id: str) -> dict:
    """An intent with no result: search for its key. Never retries the effect.

    Found: a ``done`` with ``recovered: true`` and ``acted_by`` the intent's
    writer (the recovering role only records it). Certain it never happened:
    a ``not-done``, so a new intent with the key may go ahead. Can't tell:
    exit 5, and the owner decides (``effect not-done`` or ``done-by-owner``).
    """
    root = ctx.root
    _role(ctx)
    it = _open_intent(root, intent_id)
    rules, _ = _rules(root, it.get("factory"))
    entry = _entry(rules, it["effect_type"])
    found = _search(ctx, entry, it)
    if found["found"] is None:
        err = NeedsOwner(f"can't tell whether {intent_id} happened: {found['why'] or 'the search was inconclusive'}")
        err.result = {"found": None}
        raise err
    kind = "done" if found["found"] else "not-done"
    note = "found by search" if found["found"] else "search found nothing"
    fields = {**_effect_fields(it), "evidence": found["evidence"] or {"note": note},
              "recovered": True, "acted_by": it.get("role"), "policy_hash": it.get("policy_hash")}
    if kind == "done":
        fields["content_matches"] = True
    event_id, path = _write(ctx, kind, factory=it.get("factory"), source={"kind": "ledger", "id": intent_id},
                            hash=it["hash"], fields=fields)
    return {"found": found["found"], "event": event_id, "path": str(path)}


def open_effects(ctx, factory: str | None = None) -> dict:
    """Intents with no result, effects done but not checked, and pending checks with their next time."""
    root, now = ctx.root, _now(ctx)
    opened, unchecked, due = [], [], []
    filters = {"kind": "intent"}
    if factory:
        filters["factory"] = factory
    for it in _events(root, **filters):
        state = effect_state(root, it["id"])
        row = {"effect_id": it["id"], "effect_type": it.get("effect_type"), "effect_key": it.get("effect_key"),
               "factory": it.get("factory"), "role": it.get("role"), "written_at": it.get("written_at")}
        if state["result"] is None:
            opened.append(row)
        elif state["result"]["kind"] == "not-done":
            continue
        elif state["last_check"] is None:
            unchecked.append(row)
        elif state["last_check"]["kind"] == "pending-check":
            nxt = state["last_check"].get("next_check_at")
            due.append({**row, "next_check_at": nxt, "overdue": bool(nxt) and _parse_time(nxt) <= now})
    return {"open": opened, "unchecked": unchecked, "due": due}


# --------------------------------------------------------------------------
# command line (ns.py effect ...)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ns.py effect", add_help=False)
    sub = p.add_subparsers(dest="sub")
    i = sub.add_parser("intent", add_help=False)
    i.add_argument("effect_type")
    i.add_argument("--factory", required=True)
    i.add_argument("--key", required=True)
    i.add_argument("--content-hash", required=True)
    g = i.add_mutually_exclusive_group(required=True)
    g.add_argument("--approval")
    g.add_argument("--auto")
    i.add_argument("--source")
    for name in ("done", "done-by-owner", "not-done", "check"):
        d = sub.add_parser(name, add_help=False)
        d.add_argument("intent_id")
        d.add_argument("--from", dest="from_path")
        d.add_argument("--set", dest="sets", action="append", default=[])
        d.add_argument("--source", required=name in ("done-by-owner", "not-done"))
        if name == "check":
            d.add_argument("--result", required=True)
            d.add_argument("--next-check-at")
    r = sub.add_parser("recover", add_help=False)
    r.add_argument("intent_id")
    o = sub.add_parser("open", add_help=False)
    o.add_argument("--factory")
    return p


def _parse(argv: list[str]):
    p = _parser()

    def fail(message):
        raise UsageError(message)

    p.error = fail
    for action in p._subparsers._group_actions:
        for sp in action.choices.values():
            sp.error = fail
    try:
        args = p.parse_args(argv)
    except SystemExit:
        raise UsageError(f"bad arguments: {' '.join(argv)}") from None
    if not args.sub:
        raise UsageError("effect needs a subcommand: intent, done, done-by-owner, not-done, check, recover, open")
    return args


def _input(args) -> dict:
    fields, _body = _records.load_input(args.from_path, args.sets)
    return fields or {}


def cli(argv: list[str], ctx) -> dict:
    args = _parse(list(argv))
    if args.sub == "intent":
        return intent(ctx, args.effect_type, factory=args.factory, key=args.key, content_hash=args.content_hash,
                      approval=args.approval, auto=args.auto, source=args.source)
    if args.sub == "done":
        if args.source:
            raise UsageError("done takes its source from the evidence")
        return done(ctx, args.intent_id, _input(args))
    if args.sub == "done-by-owner":
        return done_by_owner(ctx, args.intent_id, args.source, _input(args))
    if args.sub == "not-done":
        return not_done(ctx, args.intent_id, args.source, _input(args))
    if args.sub == "check":
        return check(ctx, args.intent_id, args.result, _input(args), args.next_check_at, args.source)
    if args.sub == "recover":
        return recover(ctx, args.intent_id)
    return open_effects(ctx, args.factory)
