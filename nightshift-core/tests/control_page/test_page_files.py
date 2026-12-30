"""Acceptance check 4, without a browser: the page makes no outside request, reads files only
through the artifact files feature, and its sample days are valid and up to date.
"""
import json
import re
import tempfile
from pathlib import Path

import pytest

from control_page_support import PAGE, ROOT

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

SOURCES = ["index.html", "app.js", "state.js", "style.css"]
SVG_NS = "http://www.w3.org/2000/svg"  # an XML name, never fetched
NETWORK = [r"\bfetch\s*\(", r"XMLHttpRequest", r"WebSocket", r"EventSource", r"sendBeacon", r"\bimport\s*\(",
           r"@import", r"url\s*\(", r"<iframe", r"<img", r"\.src\s*=", r"window\.open", r"location\.(href|assign|replace)"]
VENDORS = ["github", "vercel", "beads", "openai", "slack", "google"]
DAYS = ["normal", "bad", "first", "states"]


def text(name):
    return (PAGE / name).read_text()


def test_the_page_is_the_four_files():
    assert sorted(p.name for p in PAGE.iterdir() if p.is_file()) == sorted(SOURCES)


def test_no_outside_request_or_network_call():
    for name in SOURCES:
        body = text(name).replace(SVG_NS, "")
        assert not re.search(r"(https?:)?//[a-z0-9.-]+\.[a-z]{2,}", body, re.I), name
        for pattern in NETWORK:
            assert not re.search(pattern, body), (name, pattern)
    html = text("index.html")
    assert re.findall(r'(?:src|href)="([^"]+)"', html) == ["style.css", "state.js", "app.js"]


def test_reads_files_only_through_the_files_feature():
    app = text("app.js")
    assert re.findall(r"claude\.use\('([a-z]+)'\)", app) == ["files"]
    assert set(re.findall(r"\bfiles\.([a-z]+)\(", app)) == {"list", "read"}  # never download, never a write
    assert "localStorage" not in app and "indexedDB" not in app
    assert "readable: false" in app  # what can't be read is unknown, never ok
    assert "textContent" in app and "innerHTML" not in app  # file values are never markup


def test_state_module_is_pure():
    state = text("state.js")
    for word in ("document", "window", "Date.now", "new Date(", "claude"):
        assert word not in state, word


def test_nothing_is_approved_from_the_page():
    app = text("app.js")
    commands = set(re.findall(r"cmdBtn\([^,]+,\s*'([a-z/]+)", app)) | set(re.findall(r"copy\('([a-z/]+) ", app))
    assert commands <= {"show", "accept", "reject", "/factory"}, commands
    assert not re.search(r"'(approve|merge|apply) ", app)


def test_no_factory_type_in_a_copied_command():
    app = text("app.js")
    assert not re.search(r"copy\('/factory new ", app) and "/factory new development" not in app


def test_no_vendor_or_factory_names_in_the_page():
    for name in SOURCES:
        body = text(name).lower().replace(SVG_NS, "")
        for v in VENDORS:
            assert v not in body, (name, v)
        for factory in ("content", "marketing", "research", "old-site"):
            assert f"'{factory}'" not in body and f'"{factory}"' not in body, (name, factory)


def validator(name):
    schemas = [json.loads(p.read_text()) for p in (ROOT / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources([(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    return jsonschema.Draft202012Validator(json.loads((ROOT / "schemas" / "records" / f"{name}.json").read_text()), registry=registry)


@pytest.mark.parametrize("day", DAYS)
def test_sample_day_validates(day):
    base = PAGE / "samples" / day / "nightshift"
    for name in ("page", "flow", "releases", "agents", "tools", "schedules", "waiting"):
        validator(name).validate(json.loads((base / "status" / f"{name}.json").read_text()))
    page = json.loads((base / "status" / "page.json").read_text())
    for f in page["health_inputs"]["status_files"]:
        path = base / f["path"]
        if f["readable"]:
            body = json.loads(path.read_text())
            if f["path"].endswith("/status.json"):
                validator("status").validate(body)
        else:
            with pytest.raises(ValueError):
                json.loads(path.read_text())  # the sample's unreadable file really can't be read


def test_samples_are_the_generators_output():
    from make_samples import build
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "samples"
        build(out)
        made = {p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()}
        kept = {p.relative_to(PAGE / "samples"): p.read_bytes() for p in (PAGE / "samples").rglob("*") if p.is_file()}
        assert made == kept, "run python3 tests/control_page/make_samples.py"


def test_samples_cover_the_four_days():
    meta = json.loads((PAGE / "samples" / "days.json").read_text())
    assert meta["days"] == DAYS
    bad = json.loads((PAGE / "samples" / "bad" / "nightshift" / "status" / "page.json").read_text())
    groups = [n["group"] for n in bad["needs_you"]]
    assert groups[0] == "incident" and "held" in groups and groups[-1] == "doc_edits"
    assert any(b.get("icons", {}).get("blocked", {}).get("count") for b in bad["blocks"] if b["kind"] == "factory")
    assert bad["health_inputs"]["threads"]["in_use"] == bad["health_inputs"]["threads"]["max"]
    states = json.loads((PAGE / "samples" / "states" / "nightshift" / "status" / "page.json").read_text())
    assert {b["state"] for b in states["blocks"] if b["kind"] == "factory"} == {"idle", None, "ended", "setup"}
    first = json.loads((PAGE / "samples" / "first" / "nightshift" / "status" / "page.json").read_text())
    assert [b["kind"] for b in first["blocks"]] == ["orchestrator"]
