"""ns.py triage line|take: the one line a triage session hands the orchestrator (S14; plan incidents, D1).

A triage session is started from outside with the relay's fixed fields. It turns them into one line with
``triage line`` and sends it to the orchestrator, which files it with ``triage take``. The script writes
and parses the line, so no free text crosses (P11) and the format is the same in every factory. The
format is written once, in docs/cli.md ("triage"):

    triage: <factory> <severity> <key> down since <time>[ test]
    triage: <factory> <severity> <key> still-down since <time>[ repeat <n>][ test]
    triage: <factory> <severity> <key> deploy <state>[ test]

``<severity>`` is urgent, normal or low; ``<key>`` the relay's key id; ``<time>`` a UTC time
(``2026-12-31T03:11:00Z``); ``<state>`` success, failure or error. A deploy is never urgent: an urgent
one is written, and filed, as normal.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import NotFound, Refused, UsageError, records
from . import effective as eff

SEVERITIES = ("urgent", "normal", "low")
DEPLOY_STATES = ("success", "failure", "error")
KEY = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"  # the relay's id pattern (schemas/records/relay-event.json, ref)
TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
LINE_RE = re.compile(
    rf"^triage: (?P<factory>[a-z][a-z0-9]*(?:-[a-z0-9]+)*) (?P<severity>urgent|normal|low) (?P<key>{KEY}) "
    rf"(?:(?P<event>down|still-down) since (?P<since>{TIME})(?: repeat (?P<repeat>[1-9][0-9]{{0,5}}))?"
    rf"|deploy (?P<state>success|failure|error))(?P<test> test)?$")


def _severity(kind: str, severity: str) -> str:
    """A deploy is never urgent (the spec: deploys go to the queue)."""
    return "normal" if kind == "deploy" and severity == "urgent" else severity


# The fixed fields of one fire of the alert sender (incidents T1), by those names; ``state`` is a deploy's.
# The line carries key, kind, factory, severity, since, repeat and test; event, monitor, incident and
# fired_at are ids and times already in the key or the relay, so they are checked for being known names only.
FIRE_FIELDS = ("key", "event", "kind", "factory", "monitor", "severity", "incident", "since", "repeat", "test",
               "fired_at", "state")


def line(fields: dict) -> str:
    """The line for the relay's fixed fields. Exit 2 for a missing or malformed field, or one with another name."""
    other = sorted(set(fields) - set(FIRE_FIELDS))
    if other:
        raise UsageError(f"triage line takes only the fire's fixed fields, not {', '.join(other)}")
    def need(name):
        value = fields.get(name)
        if value in (None, ""):
            raise UsageError(f"triage line needs {name}")
        return str(value)

    kind = need("kind")
    if kind not in ("down", "still-down", "deploy"):
        raise UsageError(f"kind is down, still-down or deploy, not {kind!r}")
    severity = need("severity")
    if severity not in SEVERITIES:
        raise UsageError(f"severity is one of {', '.join(SEVERITIES)}, not {severity!r}")
    repeat = fields.get("repeat")
    if repeat not in (None, "") and not re.fullmatch(r"[0-9]{1,6}", str(repeat)):
        raise UsageError(f"repeat is a whole number, not {repeat!r}")
    out = f"triage: {need('factory')} {_severity(kind, severity)} {need('key')} "
    if kind == "deploy":
        out += f"deploy {need('state')}"
    else:
        out += f"{kind} since {need('since')}"
        if kind == "still-down" and repeat not in (None, "") and int(repeat) > 0:
            out += f" repeat {int(repeat)}"  # a down fire's repeat (0 or none) isn't on the line
    test = fields.get("test")
    if test not in (None, False, "false", "False", True, "true", "True"):
        raise UsageError(f"test is true or false, not {test!r}")
    if test in (True, "true", "True"):
        out += " test"
    parse(out)  # the line is only printed once it parses back, so a bad value never leaves
    return out


def parse(text) -> dict:
    """The fields of one line, or exit 2 for anything that isn't exactly one line in the format."""
    if not isinstance(text, str):
        raise UsageError("a triage line is text")
    m = LINE_RE.match(text.strip("\r\n")) if text.count("\n") <= 1 else None
    if not m:
        raise UsageError("not a triage line: expected "
                         "'triage: <factory> <severity> <key> down|still-down since <time>' "
                         "or '... deploy <state>' (docs/cli.md, triage)")
    since = m["since"]
    if since:
        try:
            records.parse_time(since)
        except Exception:  # noqa: BLE001 - a well-formed but impossible time is not a line
            raise UsageError(f"{since} isn't a time") from None
    kind = "deploy" if m["state"] else m["event"]
    out = {"factory": m["factory"], "severity": m["severity"], "key": m["key"], "kind": kind,
           "test": bool(m["test"])}
    if since:
        out["since"] = since
    if m["repeat"]:
        out["repeat"] = int(m["repeat"])
    if m["state"]:
        out["state"] = m["state"]
    if out["severity"] != _severity(kind, out["severity"]):
        raise UsageError("a deploy is never urgent")
    return out


def _intake_events(root: Path, factory: str) -> list[tuple[Path, dict]]:
    out = []
    for p in sorted((eff.factory_dir(root, factory) / "intake").glob("*.md")):
        try:
            fields, _ = records.read(p)
        except Exception:  # noqa: BLE001 - a bad intake file is the steward's finding
            continue
        if fields.get("kind") == "event":
            out.append((p, fields))
    return out


def _lead(root: Path, factory: str, rules: dict, kind: str) -> dict | None:
    """The standing lead to wake: the lead of the area the factory's alert trigger names (or its only area),
    as status/agents.json lists it, standing and not ended. None when there is none to wake."""
    trigger = "deploy" if kind == "deploy" else "alert"
    areas = [a for a in rules.get("areas") or [] if isinstance(a, dict)]
    named = next((t.get("area") for t in rules.get("triggers") or []
                  if isinstance(t, dict) and t.get("kind") == trigger and t.get("area")), None)
    area = next((a for a in areas if a.get("name") == named), None) if named else (areas[0] if len(areas) == 1 else None)
    want = area.get("lead") if area else None
    for a in records.load_agents(root):
        if a.get("factory") == factory and a.get("kind") == "lead" and a.get("standing") \
                and (want is None or a.get("role") == want):
            return {"to": "lead", "role": a["role"], "thread": a.get("thread"), "area": area.get("name") if area else None}
    return None


def take(ctx, text: str) -> dict:
    """``triage take LINE`` (the orchestrator): file the line's intake event and say who to wake."""
    from . import apply
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused("only the orchestrator takes a triage line")
    got = parse(text)
    root = Path(ctx.root)
    factory = got["factory"]
    ns = eff.read_yaml_if(root / "nightshift.yaml") or {}
    if factory not in (ns.get("factories") or []):
        raise NotFound(f"no factory {factory!r} in nightshift.yaml")
    rules = eff.effective(root, factory)[0]
    urgent = got["severity"] == "urgent"  # parse() already refused an urgent deploy
    is_paused = factory in apply.paused(root)

    earlier = [(p, f) for p, f in _intake_events(root, factory) if f.get("incident_key") == got["key"]]
    if earlier:
        # A repeat of a key already filed: one hand-over per key, so nothing new is filed; the orchestrator
        # checks the lead took it (the 5-minute fallback of the 2-minute reminder).
        path, intake = earlier[0]
        filed = False
    else:
        fields = {"kind": "event", "source": {"kind": "relay", "id": got["key"]}, "trust": "trusted",
                  "severity": got["severity"], "incident_key": got["key"], "triaged_at": records.now_iso(ctx),
                  "fields": {k: got[k] for k in ("kind", "since", "repeat", "state", "test") if k in got},
                  "filed_by": ctx.role, "received_at": records.now_iso(ctx)}
        out = records.write_record(ctx, "intake", fields, factory=factory)
        path, intake, filed = root / out["path"], {"id": out["id"]}, True
    if is_paused:
        wake = None
    elif urgent:
        wake = _lead(root, factory, rules, got["kind"]) or {"to": "queue", "why": "no standing lead to wake"}
    else:
        wake = {"to": "queue"}
    return {"line": got, "intake": intake.get("id"), "path": records.rel(ctx, path), "filed": filed,
            "paused": is_paused, "wake": wake}


def cli(argv, ctx) -> dict:
    """``triage line --from FILE | --set k=v ...``, ``triage take LINE``."""
    sub = argv[0] if argv else ""
    if sub == "line":
        p = records._parser("triage line")
        p.add_argument("--from", dest="from_path")
        p.add_argument("--set", action="append", default=[])
        a = records._parse(p, argv[1:])
        fields, _ = records.load_input(a.from_path, a.set)
        return {"line": line(fields)}
    if sub == "take":
        p = records._parser("triage take")
        p.add_argument("line")
        a = records._parse(p, argv[1:])
        return take(ctx, a.line)
    raise UsageError("triage needs a subcommand: line, take")
