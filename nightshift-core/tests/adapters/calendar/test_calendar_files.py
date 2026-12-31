"""The files calendar adapter (calendar plan T2, acceptance check 2).

Adds, gets, updates, cancels and lists entries across a month boundary; nothing is deleted;
two calendars in one factory, and calendars of one name in two factories, don't mix; a name
becomes its folder by the one rule, and two names giving one folder are refused by the
validator. Every value is made up.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[3]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from nslib import CheckFailed, NotFound, Refused, UsageError, calendar, records, validate  # noqa: E402

HERE = CORE / "adapters" / "calendar" / "files"
NOW = "2027-01-30T09:00:00Z"


def load():
    spec = importlib.util.spec_from_file_location("test_calendar_files", HERE / "adapter.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def cal(ns_root):
    mod = load()
    (ns_root / "status").mkdir()
    (ns_root / "status" / "agents.json").write_text(json.dumps({"agents": [
        {"role": "content-lead", "kind": "lead", "factory": "content", "state": "running"},
        {"role": "site-lead", "kind": "lead", "factory": "website", "state": "running"}]}))

    def at(now=NOW, role="content-lead"):
        return mod.Calendar(records.make_ctx(ns_root, role=role, now=records.parse_time(now)))
    return at


def files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*.md"))


def entry(name="Content calendar", title="Post", start="2027-01-30", **extra):
    return {"calendar": name, "title": title, "start": start, "end": None, "status": "planned", "refs": [],
            "notes": None, **extra}


# --------------------------------------------------------------------------
# The manifest


def test_the_manifest_is_valid():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    docs = [json.loads(p.read_text()) for p in (CORE / "schemas").rglob("*.json")]
    reg = referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])
    schema = json.loads((CORE / "schemas/adapters/calendar.schema.json").read_text())
    man = records.parse_yaml((HERE / "adapter.yaml").read_text())
    jsonschema.Draft202012Validator(schema, registry=reg).validate(man)
    assert man["capabilities"] == {"lives_in": "project_files", "shared": False, "timezones": True,
                                   "reached_via": "files"}


# --------------------------------------------------------------------------
# The folder rule


@pytest.mark.parametrize("name, want", [
    ("Content calendar", "content-calendar"),
    ("  Release -- Dates!! ", "release-dates"),
    ("Q1/2027 reviews", "q1-2027-reviews"),
    ("Café plans", "caf-plans"),
    ("already-folded", "already-folded"),
])
def test_folder_rule(name, want):
    assert calendar.folder(name) == want


def test_a_name_with_no_letters_or_digits_has_no_folder():
    with pytest.raises(UsageError):
        calendar.folder("--- !!")


# --------------------------------------------------------------------------
# The operations


def test_add_get_update_cancel_and_list_across_a_month_boundary(cal, ns_root):
    c = cal()
    jan = c.add("content", entry(title="Year review", start="2027-01-30", refs=["year-review/v1/T2"]))
    feb = c.add("content", entry(title="Launch call", start="2027-02-01T15:00:00+05:30",
                                 end="2027-02-01T15:30:00+05:30"))
    c.add("content", entry(title="Too late", start="2027-03-01"))
    assert jan["path"].startswith("factories/content/calendars/content-calendar/2027-01/")
    assert feb["path"].startswith("factories/content/calendars/content-calendar/2027-02/")

    got = c.get("content", jan["id"])
    assert got["title"] == "Year review" and got["updated_by"] == "content-lead" and got["refs"] == ["year-review/v1/T2"]

    listed = c.list("content", "Content calendar", "2027-01-15", "2027-02-28")
    assert [e["title"] for e in listed] == ["Year review", "Launch call"]  # oldest first; March left out
    assert listed[1]["start"] == "2027-02-01T15:00:00+05:30"  # the offset kept as given

    later = cal(now="2027-01-31T08:00:00Z")
    up = later.update("content", jan["id"], {"status": "confirmed", "notes": "Booked."})
    assert (up["status"], up["notes"], up["updated_at"]) == ("confirmed", "Booked.", "2027-01-31T08:00:00Z")

    before = files(ns_root)
    gone = later.cancel("content", jan["id"], "moved to the spring")
    assert gone["status"] == "cancelled" and gone["notes"] == "Booked.; cancelled: moved to the spring"
    assert files(ns_root) == before  # the file stays
    assert later.cancel("content", jan["id"], "again") == gone  # cancelling twice changes nothing
    assert [e["status"] for e in c.list("content", "Content calendar", "2027-01-01", "2027-03-31")] == [
        "cancelled", "planned", "planned"]


def test_nothing_is_ever_deleted(cal, ns_root):
    c = cal()
    seen = []
    for n in range(3):
        e = c.add("content", entry(title=f"Post {n}", start=f"2027-01-2{n}"))
        c.update("content", e["id"], {"title": f"Post {n}b"})
        c.cancel("content", e["id"], "dropped")
        now = files(ns_root)
        assert set(seen) <= set(now)
        seen = now
    assert len(seen) == 3


def test_an_update_into_another_month_is_refused(cal):
    c = cal()
    e = c.add("content", entry(start="2027-01-30"))
    with pytest.raises(Refused):
        c.update("content", e["id"], {"start": "2027-02-02"})
    assert c.update("content", e["id"], {"start": "2027-01-31"})["start"] == "2027-01-31"
    with pytest.raises(UsageError):
        c.update("content", e["id"], {"calendar": "Release dates"})


def test_a_bad_entry_is_refused_before_anything_is_written(cal, ns_root):
    with pytest.raises(CheckFailed):
        cal().add("content", entry(status="deleted"))
    assert files(ns_root) == []


def test_two_calendars_in_one_factory_dont_mix(cal):
    c = cal()
    c.add("content", entry(name="Content calendar", title="Post"))
    c.add("content", entry(name="Release dates", title="v2 out"))
    assert [e["title"] for e in c.list("content", "Content calendar", "2027-01-01", "2027-01-31")] == ["Post"]
    assert [e["title"] for e in c.list("content", "Release dates", "2027-01-01", "2027-01-31")] == ["v2 out"]


def test_one_name_in_two_factories_is_two_calendars(cal):
    c = cal()
    mine = c.add("content", entry(title="Ours"))
    theirs = cal(role="site-lead").add("website", entry(title="Theirs"))
    assert [e["title"] for e in c.list("content", "Content calendar", "2027-01-01", "2027-01-31")] == ["Ours"]
    assert [e["title"] for e in c.list("website", "Content calendar", "2027-01-01", "2027-01-31")] == ["Theirs"]
    with pytest.raises(NotFound):
        c.get("content", theirs["id"])
    assert c.get("content", mine["id"])["title"] == "Ours"


def test_list_refuses_an_end_before_its_start(cal):
    with pytest.raises(UsageError):
        cal().list("content", "Content calendar", "2027-02-01", "2027-01-01")


# --------------------------------------------------------------------------
# The validator


class _Project:
    def __init__(self, scope, areas=()):
        self.findings = []
        self.factories = {"content": {"effective": {
            "tools": {"cal": {"role": "calendar"}, "code": {"role": "code_host"}},
            "scope": scope, "areas": list(areas)}}}

    def add(self, rule, path, message):
        self.findings.append({"rule": rule, "path": path, "message": message})


def test_the_validator_refuses_two_names_giving_one_folder():
    p = _Project({"cal": ["Content calendar", "content-calendar!"], "code": ["Content calendar"]})
    validate.rule_calendars(p)
    assert [(f["rule"], f["path"]) for f in p.findings] == [("names", "factories/content/scope")]
    assert "the same folder 'content-calendar'" in p.findings[0]["message"]


def test_the_validator_reads_area_scopes_too_and_passes_distinct_names():
    p = _Project({"cal": ["Content calendar", "Release dates"]},
                 [{"name": "posts", "scope": {"cal": ["Content Calendar"]}}])
    validate.rule_calendars(p)
    assert len(p.findings) == 1 and "'Content Calendar'" in p.findings[0]["message"]
    ok = _Project({"cal": ["Content calendar", "Release dates"]})
    validate.rule_calendars(ok)
    assert ok.findings == []
