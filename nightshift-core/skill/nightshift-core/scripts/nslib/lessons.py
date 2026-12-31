"""Lessons (S10): ``lesson add`` writes one new file per lesson to ``lessons/inbox/``.

A lesson is never a rule. The steward drafts doc edits from lessons
(``lessons draft``, below), and only the owner's accept changes a doc
(``lessons answer`` and ``lessons apply``, which come with learning T5).

Writers: a lead (for its own factory), the orchestrator or the steward.
Workers send theirs to their lead in a report and subagents return theirs to
their parent, so ``lesson add`` refuses workers, reviewers and every other kind.
"""

from __future__ import annotations

import re
from pathlib import Path

from datetime import timedelta

from . import NotEnabled, NotFound, Refused, UsageError, hashing, ids, records

WRITER_KINDS = ("lead", "orchestrator", "steward")


def _ref_patterns() -> dict:
    """{origin kind: ref pattern}, read from schemas/records/lesson.json so the schema stays the one source."""
    sch = records.schema("lesson")
    common = records.schema("common")["$defs"]
    out = {}
    for rule in sch["properties"]["origin"]["allOf"]:
        when = rule["if"]["properties"]["kind"]
        ref = rule["then"]["properties"]["ref"]
        if "$ref" in ref:
            ref = common[ref["$ref"].rpartition("/")[2]]
        for kind in when.get("enum") or [when["const"]]:
            out[kind] = ref["pattern"]
    return out


def origin_kinds() -> list:
    return list(records.schema("lesson")["properties"]["origin"]["properties"]["kind"]["enum"])


def check_origin(origin) -> dict:
    """The origin as {kind, ref}. Exit 3 without one; 2 for an unknown kind or a ref of the wrong form."""
    if origin in (None, "", {}):
        raise Refused("a lesson needs an origin: what it was learned from (docs/formats.md, Learning)")
    if not isinstance(origin, dict) or set(origin) - {"kind", "ref"}:
        raise UsageError("origin is {kind, ref} and nothing else")
    kind, ref = origin.get("kind"), origin.get("ref")
    if kind not in origin_kinds():
        raise UsageError(f"origin kind {kind!r} isn't one of {', '.join(origin_kinds())}")
    if not isinstance(ref, str) or not ref:
        raise Refused(f"a {kind} origin needs its ref")
    if not re.match(_ref_patterns()[kind], ref):
        raise UsageError(f"{ref!r} isn't the form of a {kind} origin's ref (docs/formats.md, Learning)")
    return {"kind": kind, "ref": ref}


def origin_untrusted(root, origin) -> bool:
    """Whether the origin is itself untrusted: a record it names (a ledger event, a run) that says
    ``trust: untrusted``. An origin that can't be found here is left to ``lessons draft``, which drops it."""
    ref = origin["ref"]
    if not ids.is_id(ref):
        return False
    path = records.find_by_id(root, ref)
    if path is None:
        return False
    fields, _ = records.read(path)
    return fields.get("trust") == "untrusted"


def _writer(ctx, factory):
    records.need_role(ctx)
    kind = records.role_kind(ctx.root, ctx.role)
    if kind not in WRITER_KINDS:
        raise Refused(f"{ctx.role} ({kind or 'no kind'}) can't write a lesson: workers send theirs to "
                      "their lead in a report, reviewers in their findings; a lead, the orchestrator "
                      "or the steward writes it")
    if kind == "lead":
        agent = records.find_agent(ctx.root, ctx.role) or {}
        if factory is None or agent.get("factory") != factory:
            raise Refused(f"{ctx.role} writes lessons of its own factory {agent.get('factory')!r} only")


def add(ctx, fields: dict, body: str = "") -> dict:
    """Write one new lesson file. Returns {id, path}."""
    fields = {k: v for k, v in fields.items() if k not in ("skill", "written_at", "role", "run", "id")}
    if "factory" not in fields:
        raise UsageError("a lesson names its factory, or factory: null for a project-wide lesson")
    factory = fields["factory"]
    if factory is not None:
        records.check_name(factory, "factory")
    _writer(ctx, factory)
    fields["origin"] = check_origin(fields.get("origin"))
    if fields.get("trust") == "trusted" and origin_untrusted(ctx.root, fields["origin"]):
        raise Refused(f"origin {fields['origin']['ref']} is untrusted, so the lesson is too: write trust: untrusted")
    for _ in range(ids.NEW_ID_TRIES):
        rid = ids.new_id(ctx.role, now=ctx.now)
        data = records.stamp(fields, ctx, rid)
        missing = records.missing_fields("lesson", data)
        invalid = records.bad_values("lesson", data)
        if missing or invalid:
            parts = ([f"misses {', '.join(missing)}"] if missing else []) + (
                [f"has values the schema doesn't allow: {'; '.join(invalid)}"] if invalid else [])
            raise UsageError("lesson " + " and ".join(parts))
        path = Path(ctx.root) / "lessons" / "inbox" / f"{rid}.md"
        try:
            ids.write_new(path, records.join_front_matter(data, body))
            return {"id": rid, "path": records.rel(ctx, path)}
        except FileExistsError:
            continue
    raise Refused(f"no free id for {ctx.role} in lessons/inbox/")


def cli(argv, ctx) -> dict:
    """``lesson add --from FILE``."""
    if not argv or argv[0] != "add":
        raise UsageError("lesson needs a subcommand: add")
    p = records._parser("lesson add")
    p.add_argument("--from", dest="from_path", required=True)
    a = records._parse(p, argv[1:])
    fields, body = records.load_input(a.from_path, [])
    return add(ctx, fields, body)


def lessons_cli(argv, ctx) -> dict:
    """``lessons draft [--factory NAME]``; ``answer`` and ``apply`` come with learning T5."""
    sub = argv[0] if argv else ""
    if sub == "draft":
        p = records._parser("lessons draft")
        p.add_argument("--factory")
        a = records._parse(p, argv[1:])
        return draft(ctx, a.factory)
    if sub in ("answer", "apply"):
        raise NotEnabled(f"lessons {sub} isn't built yet (learning T5)")
    raise UsageError("lessons needs a subcommand: draft, answer, apply")


# --------------------------------------------------------------------------
# lessons draft (learning T3)
# --------------------------------------------------------------------------
#
# The steward turns lessons into exact doc edits, one place per edit, before the daily report.
# A doc's places are its rule lines (``[R-12] ...``) or, in a prose doc, its lines under a
# heading (the place is the heading). A lesson is matched to the place whose words it shares
# most; a match is reworded, no match is added after the doc's last rule or under the closest
# heading. Sightings are counted in lessons/seen.json, never in the docs.

SEEN = "lessons/seen.json"
RULE_RE = re.compile(r"^(?P<lead>\s*(?:[-*]\s+)?)(?P<id>\[R-(?P<n>[1-9][0-9]*)\])\s*(?P<text>.*\S)\s*$")
HEADING_RE = re.compile(r"^#{1,6}\s+\S")
WORD_RE = re.compile(r"[a-z0-9]+")
NEGATIONS = {"never", "not", "no", "dont", "don", "t", "nothing", "without", "avoid"}
STOP = {"a", "an", "the", "and", "or", "to", "of", "in", "on", "for", "it", "is", "be", "before", "after",
        "with", "by", "at", "as", "its", "this", "that", "always", "must", "should"} | NEGATIONS
MATCH = 0.4      # share of words for a lesson to be about a place, or two lessons about one new rule
CONFLICT = 0.6   # share of words for two rules, one negated, to conflict
DUPLICATE = 0.8  # share of words for two lessons from one origin to be the same lesson
RETIRE_DAYS = 90
STRONG = ("correction", "rejected-approval")  # seen once is enough for these


def _words(text) -> set:
    return {w for w in WORD_RE.findall(str(text).lower().replace("'", "")) if w not in STOP}


def _share(a, b) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def _negated(text) -> bool:
    return bool(set(WORD_RE.findall(str(text).lower().replace("'", ""))) & NEGATIONS)


def _norm(text) -> str:
    return " ".join(WORD_RE.findall(str(text).lower()))


def doc_places(text) -> tuple[list, bool]:
    """([{place, line, text, lead}], has_rules). Rule lines if the doc has any, else the non-empty
    lines under each heading, with the heading as their place. Front matter is left out."""
    _, body = records.split_front_matter(text)
    lines = body.split("\n")
    rules = [m for m in (RULE_RE.match(l) for l in lines) if m]
    if rules:
        return [{"place": m["id"], "line": m.group(0), "text": m["text"], "lead": m["lead"], "n": int(m["n"])}
                for m in rules], True
    out, heading = [], None
    for line in lines:
        if HEADING_RE.match(line):
            heading = line.strip()
        elif heading and line.strip():
            out.append({"place": heading, "line": line, "text": line.strip().lstrip("-* ").strip(), "lead": ""})
    return out, False


def doc_kind(path, fields) -> str:
    """principles for principles.md, else the doc's own front matter kind if it is policy, else reference."""
    if Path(path).name == "principles.md":
        return "principles"
    return "policy" if fields.get("kind") == "policy" else "reference"


def origin_exists(root, lesson) -> bool:
    """Whether a lesson's origin can be found: the ledger event, the run, the decision, the incident key.
    A correction's message can't be read from here, so its id's form (checked by lesson add) is the check."""
    root = Path(root)
    kind, ref = lesson["origin"]["kind"], lesson["origin"]["ref"]
    if kind == "correction":
        return True
    if kind == "rejected-approval":
        return any((root / "ledger").glob(f"*/{ref}.md"))
    if kind == "review-finding":
        return records.find_by_id(root, ref) is not None
    if kind == "incident":
        for p in sorted(root.glob("factories/*/intake/*.md")):
            if records.read(p)[0].get("incident_key") == ref:
                return True
        return False
    if kind == "decision":
        slug, _, d = ref.rpartition("/")
        pattern = f"factories/*/plans/{slug}/decisions.md" if slug else "factories/*/plans/*/v*/decisions.md"
        heading = re.compile(rf"^##\s+{re.escape(d)}\b", re.M)
        return any(heading.search(p.read_text(encoding="utf-8")) for p in sorted(root.glob(pattern)))
    return False


def _read_seen(root) -> dict:
    data = records.read_json(Path(root) / SEEN, None) or {}
    return {(e["doc"], e["place"]): dict(e) for e in data.get("places") or []}


def _see(seen, doc, place, lesson):
    """Count one sighting, once per lesson."""
    key = (doc, place)
    e = seen.get(key) or {"doc": doc, "place": place, "sightings": 0, "first_seen": lesson["written_at"],
                          "last_seen": lesson["written_at"], "lessons": []}
    if lesson["id"] not in e["lessons"]:
        e["lessons"].append(lesson["id"])
        e["sightings"] = len(e["lessons"])
        if records.parse_time(lesson["written_at"]) > records.parse_time(e["last_seen"]):
            e["last_seen"] = lesson["written_at"]
        if records.parse_time(lesson["written_at"]) < records.parse_time(e["first_seen"]):
            e["first_seen"] = lesson["written_at"]
    seen[key] = e
    return e


def _edits(root) -> list:
    out = []
    for p in sorted((Path(root) / "lessons").glob("*/*.md")):
        if p.parent.name != "inbox" and not p.name.startswith("."):
            out.append(records.read(p)[0])
    return out


def _doc_path(root, doc):
    """The doc's file under the root, or None for a repo doc or a path outside the root."""
    if not doc or str(doc).startswith("repo:") or Path(doc).is_absolute() or ".." in Path(doc).parts:
        return None
    p = Path(root) / doc
    return p if p.is_file() else None


def _save_edit(ctx, fields) -> dict:
    """Write one doc edit with the next L-number, then give that number (number give L)."""
    from . import numbers
    _, nxt, _ = numbers.scan(ctx.root)
    for _ in range(ids.NEW_ID_TRIES):
        eid = ids.new_id(ctx.role, now=ctx.now)
        data = records.stamp({**fields, "number": f"L-{nxt['L']}", "state": "open", "first_shown": None}, ctx, eid)
        missing, invalid = records.missing_fields("doc-edit", data), records.bad_values("doc-edit", data)
        if missing or invalid:
            raise UsageError(f"doc edit misses {missing} or has bad values {invalid}")
        path = Path(ctx.root) / "lessons" / ctx.now.strftime("%Y-%m") / f"{eid}.md"
        try:
            ids.write_new(path, records.join_front_matter(data, ""))
        except FileExistsError:
            continue
        number, _ = numbers.give_lesson(ctx, eid, hashing.digest_file(path))
        if number != data["number"]:
            raise Refused(f"{eid} was saved as {data['number']} but given {number}: another writer gave L-numbers")
        return {"id": eid, "number": number, "doc": data["doc"], "place": data["place"], "action": data["action"]}
    raise Refused(f"no free id for {ctx.role} under lessons/")


def draft(ctx, factory=None) -> dict:
    """Draft doc edits from the inbox. Steward only. Returns {drafted, dropped, flags}."""
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "steward":
        raise Refused("only the steward drafts doc edits from lessons")
    root = Path(ctx.root)
    if factory is not None:
        records.check_name(factory, "factory")
        if not (root / "factories" / factory).is_dir():
            raise NotFound(f"no factory {factory}")
    edits = _edits(root)
    drafted_from = {o for e in edits for o in e.get("origins") or []}
    # Places an open reword, merge or retire already holds (an add only names where it goes after).
    open_places = {(e.get("doc"), e.get("place")) for e in edits if e.get("state") == "open" and e.get("action") != "add"}
    rejected = {o for e in edits if e.get("state") == "rejected" for o in e.get("origins") or []}
    seen = _read_seen(root)
    dropped, flags, drafted, used = [], [], [], {}

    lessons = []
    inbox = root / "lessons" / "inbox"
    for p in sorted(inbox.glob("*.md")) if inbox.is_dir() else []:
        if p.name.startswith("."):
            continue
        fields, _ = records.read(p)  # BadRecord (exit 1) names the file
        if factory is not None and fields.get("factory") != factory:
            continue
        if fields.get("id") in drafted_from:
            continue
        lessons.append(fields)
    lessons.sort(key=lambda l: (records.parse_time(l["written_at"]), l["id"]))
    # A rejected edit comes back only with a new origin: the origins of its lessons can't bring it back.
    rejected_origins = set()
    for lid in rejected:
        path = inbox / f"{lid}.md"
        if path.is_file():
            o = records.read(path)[0].get("origin") or {}
            rejected_origins.add((o.get("kind"), o.get("ref")))

    def drop(lesson, why):
        dropped.append({"lesson": lesson["id"], "why": why})

    kept, firsts = [], []
    for lesson in lessons:
        if lesson.get("trust") != "trusted":
            drop(lesson, "untrusted: kept, never drafted")
            continue
        if (lesson["origin"]["kind"], lesson["origin"]["ref"]) in rejected_origins:
            drop(lesson, "its origin is behind a rejected edit, which comes back only with a new origin")
            continue
        if not origin_exists(root, lesson):
            drop(lesson, f"its origin {lesson['origin']['kind']} {lesson['origin']['ref']} doesn't exist")
            continue
        path = _doc_path(root, lesson.get("doc"))
        if path is None:
            drop(lesson, f"no doc here to edit: {lesson.get('doc') or 'none named'}")
            continue
        # A duplicate: the same text for the same doc, or the same origin saying nearly the same thing.
        dup = next((f["id"] for f in firsts if f["doc"] == lesson["doc"] and (
            _norm(f["text"]) == _norm(lesson["text"])
            or (f["origin"] == lesson["origin"] and _share(f["text"], lesson["text"]) >= DUPLICATE))), None)
        if dup:
            drop(lesson, f"duplicate of {dup}")
            continue
        firsts.append(lesson)
        kept.append((lesson, path))

    # Group by doc and place: a rule or heading it matches, else a new rule shared with similar lessons.
    groups, docs = {}, {}
    for lesson, path in kept:
        doc = lesson["doc"]
        if doc not in docs:
            fields, _ = records.read(path)
            docs[doc] = (path, fields, path.read_text(encoding="utf-8"))
        places, has_rules = doc_places(docs[doc][2])
        best = max(places, key=lambda pl: _share(pl["text"], lesson["text"]), default=None)
        if best is not None and _share(best["text"], lesson["text"]) >= MATCH:
            _see(seen, doc, best["place"], lesson)
            groups.setdefault((doc, best["place"], "reword"), {"lessons": [], "place": best})["lessons"].append(lesson)
            continue
        new = next((k for k, g in groups.items() if k[0] == doc and k[2] == "add"
                    and _share(g["lessons"][0]["text"], lesson["text"]) >= MATCH), None)
        if new:
            groups[new]["lessons"].append(lesson)
        else:
            groups[(doc, lesson["id"], "add")] = {"lessons": [lesson], "place": None}

    for (doc, place_key, action), g in groups.items():
        ls = g["lessons"]
        path, front, text = docs[doc]
        places, has_rules = doc_places(text)
        place = g["place"]
        count = seen[(doc, place["place"])]["sightings"] if place else len(ls)
        if count < 2 and not any(l["origin"]["kind"] in STRONG for l in ls):
            for l in ls:
                drop(l, "one-off: seen once, and not a correction or a rejection")
            continue
        newest = ls[-1]
        if action == "reword":
            if (doc, place["place"]) in open_places:
                for l in ls:
                    drop(l, f"duplicate: an open edit already covers {place['place']} in {doc}")
                continue
            if _norm(place["text"]) == _norm(newest["text"]):
                for l in ls:
                    drop(l, f"duplicate: {place['place']} already says it")
                continue
            new = f"{place['lead']}{place['place']} {newest['text']}" if has_rules else f"{place['lead']}{newest['text']}"
            fields = {"place": place["place"], "action": "reword", "old": place["line"], "new": new}
        else:
            if has_rules:
                # A new rule goes after the doc's last one, with the next free id, counting open adds.
                after = max(places, key=lambda pl: pl["n"])
                used[doc] = max(used.get(doc, after["n"]), after["n"], *(
                    int(m[1]) for e in edits if e.get("doc") == doc and e.get("state") == "open"
                    and e.get("action") == "add" for m in [re.search(r"\[R-([0-9]+)\]", str(e.get("new")))] if m)) + 1
                fields = {"place": after["place"], "action": "add", "old": None,
                          "new": f"{after['lead']}[R-{used[doc]}] {newest['text']}"}
            else:
                after = max(places, key=lambda pl: _share(pl["text"], newest["text"]), default=None)
                if after is None:
                    for l in ls:
                        drop(l, f"no rule or heading in {doc} to place it under")
                    continue
                fields = {"place": after["place"], "action": "add", "old": None, "new": f"- {newest['text']}"}
        fields.update({"factory": newest.get("factory"), "doc": doc, "doc_kind": doc_kind(path, front),
                       "why": f"{len(ls)} lesson(s): {newest['text']}"[:200], "origins": [l["id"] for l in ls]})
        drafted.append(_save_edit(ctx, fields))
        if fields["action"] != "add":
            open_places.add((doc, fields["place"]))

    # Retire a rule with no sightings for 90 days; flag two rules that say opposite things.
    cutoff = ctx.now - timedelta(days=RETIRE_DAYS)
    for (doc, place), e in sorted(seen.items()):
        path = _doc_path(root, doc)
        if path is None or (doc, place) in open_places or records.parse_time(e["last_seen"]) >= cutoff:
            continue
        # A retire edit written since the place's last sighting, in any state, is its answer: a rejected,
        # accepted or dropped retire comes back only once a new lesson sees the place.
        if any(x.get("action") == "retire" and x.get("doc") == doc and x.get("place") == place
               and records.parse_time(x["written_at"]) >= records.parse_time(e["last_seen"]) for x in edits):
            continue
        if factory is not None and not doc.startswith(f"factories/{factory}/"):
            continue
        front, _ = records.read(path)
        rule = next((pl for pl in doc_places(path.read_text(encoding="utf-8"))[0] if pl["place"] == place), None)
        if rule is None:
            continue
        drafted.append(_save_edit(ctx, {
            "place": place, "action": "retire", "old": rule["line"], "new": None,
            "factory": doc.split("/")[1] if doc.startswith("factories/") else None,
            "doc": doc, "doc_kind": doc_kind(path, front),
            "why": f"no sightings for {RETIRE_DAYS} days (last {e['last_seen']})", "origins": e["lessons"][-3:]}))
        open_places.add((doc, place))

    checked = sorted({d for d, _ in seen} | set(docs))
    for doc in checked:
        path = _doc_path(root, doc)
        if path is None or (factory is not None and not doc.startswith(f"factories/{factory}/")):
            continue
        places = doc_places(path.read_text(encoding="utf-8"))[0]
        for i, a in enumerate(places):
            for b in places[i + 1:]:
                if _negated(a["text"]) != _negated(b["text"]) and _share(a["text"], b["text"]) >= CONFLICT:
                    flags.append({"doc": doc, "places": [a["place"], b["place"]],
                                  "why": "the two rules seem to say opposite things"})

    if seen or (root / SEEN).is_file():  # nothing seen yet writes nothing
        records.write_json_if_changed(root / SEEN, {"role": ctx.role, "places": [seen[k] for k in sorted(seen)]}, ctx)
    return {"drafted": drafted, "dropped": dropped, "flags": flags}
