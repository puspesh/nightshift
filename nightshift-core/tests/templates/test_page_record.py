"""control-page T1: the status/page.json record and its cli contract.

page.json holds counts, orders and inputs for the control page, never a state that depends on
the clock (control-page decision D1). The example validates with the jsonschema package
(docs/formats.md, "Checking a record"), its Needs you order and icon counts follow the spec, and
the cases the schema must refuse are refused. docs/formats.md and docs/cli.md describe it.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
GROUPS = ["incident", "doable", "held", "doc_edits"]
# Clock-dependent states the page decides at view time; page.json must never hold one.
VIEW_TIME = {"age", "display_state", "block_state", "problems", "health_problems", "problem_count",
             "status_line", "silent", "stale", "not_heard_from", "is_ok", "ok", "over_limit", "red"}


def validator():
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / "page.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


@pytest.fixture(scope="module")
def page():
    return validator()


def refused(v, record):
    return list(v.iter_errors(record))


def example(page):
    return copy.deepcopy(page[1]["examples"][0])


def test_example_validates_and_is_the_orchestrators(page):
    v, s = page
    assert s["examples"]
    for ex in s["examples"]:
        v.validate(ex)
    assert s["x-path"] == "status/page.json" and s["x-writer"] == "the orchestrator"
    assert set(s["required"]) == {"needs_you", "blocks", "health_inputs", "latest", "freeze", "published"}


def test_needs_you_follows_the_fixed_order(page):
    ex = example(page)
    items = ex["needs_you"]
    ranks = [GROUPS.index(i["group"]) for i in items]
    assert ranks == sorted(ranks) and set(ranks) == {0, 1, 2, 3}  # the example shows every group
    doable = [i for i in items if i["group"] == "doable"]
    assert doable == sorted(doable, key=lambda i: (-i["unblocks"], i["since"]))
    folds = [i for i in items if i["group"] == "doc_edits"]
    assert len(folds) == 1 and items[-1] is folds[0] and folds[0]["count"] == len(folds[0]["numbers"])
    for i in items:
        if i["group"] != "doc_edits":
            assert i["command"] == f"show {i['number']}"
        assert i["icon"] == "urgent" if i["group"] == "incident" else True


def test_needs_you_refusals(page):
    v, _ = page
    ex = example(page)
    first = next(n for n, i in enumerate(ex["needs_you"]) if i["group"] == "doable")
    for field in ("group", "number", "icon", "short", "since", "command", "source", "unblocks"):
        bad = copy.deepcopy(ex)
        del bad["needs_you"][first][field]
        assert refused(v, bad), field
    bad = copy.deepcopy(ex)
    bad["needs_you"][first]["kind"] = "lesson"  # doc edits are folded, never listed one by one
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["needs_you"][first]["icon"] = "star"
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["needs_you"][first]["command"] = "accept R-91"  # the page copies show, nothing is approved from it
    assert refused(v, bad)
    fold = next(n for n, i in enumerate(ex["needs_you"]) if i["group"] == "doc_edits")
    bad = copy.deepcopy(ex)
    bad["needs_you"][fold]["numbers"] = ["R-3"]
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["needs_you"][fold]["count"] = 0
    assert refused(v, bad)


def factory_blocks(ex):
    return [b for b in ex["blocks"] if b["kind"] == "factory"]


def test_icon_counts_equal_their_lists(page):
    ex = example(page)
    waiting = [i for i in ex["needs_you"] if i["group"] != "doc_edits"]
    for b in factory_blocks(ex):
        icons = b["icons"]
        for key in ("needs_you", "in_progress", "blocked"):
            assert icons[key]["count"] == len(icons[key]["items"]), (b["name"], key)
        agents = icons["agents"]
        assert agents["all"] == len(agents["items"])
        assert agents["running"] == sum(a["state"] == "running" for a in agents["items"])
        # the needs-you icon counts the factory's waiting items, doc edits left out
        assert icons["needs_you"]["items"] == [i["number"] for i in waiting if i["factory"] == b["name"]]
        assert all(not n.startswith("L-") for n in icons["needs_you"]["items"])
    assert ex["blocks"][-1]["kind"] == "orchestrator"
    assert sum(b["kind"] == "orchestrator" for b in ex["blocks"]) == 1


def test_block_refusals(page):
    v, _ = page
    ex = example(page)
    for field in ("written_at", "state", "reason", "open_work", "run_deadline", "ended_at",
                  "setup_todos_open", "goal", "stuck", "icons", "source", "readable"):
        bad = copy.deepcopy(ex)
        del bad["blocks"][0][field]
        assert refused(v, bad), field
    for icon in ("incident", "release", "needs_you", "agents", "in_progress", "blocked"):
        bad = copy.deepcopy(ex)
        del bad["blocks"][0]["icons"][icon]
        assert refused(v, bad), icon
    bad = copy.deepcopy(ex)
    bad["blocks"][0]["icons"]["needs_you"]["items"].append("L-12")  # doc edits never counted
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    del bad["blocks"][-1]["threads"]  # the orchestrator's one icon
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["blocks"][-1]["goal"] = None  # the orchestrator has no ring
    assert refused(v, bad)


def test_unreadable_file_is_listed_never_ok(page):
    v, _ = page
    ex = example(page)
    unreadable = [f for f in ex["health_inputs"]["status_files"] if not f["readable"]]
    assert unreadable and all(f["written_at"] is None for f in unreadable)
    unknown = [b for b in factory_blocks(ex) if not b["readable"]]
    assert unknown and {b["source"] for b in unknown} <= {f["path"] for f in unreadable}
    bad = copy.deepcopy(ex)
    bad["health_inputs"]["status_files"][-1]["written_at"] = "2026-12-30T16:00:00+08:00"
    assert refused(v, bad)  # an unreadable file has no time to show
    bad = copy.deepcopy(ex)
    bad["health_inputs"]["status_files"][0]["written_at"] = None
    assert refused(v, bad)  # a readable one always has its time
    n = next(i for i, b in enumerate(ex["blocks"]) if b["kind"] == "factory" and not b["readable"])
    bad = copy.deepcopy(ex)
    bad["blocks"][n]["state"] = "running"  # an unknown block never carries a state to show
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["blocks"][0]["written_at"] = None
    assert refused(v, bad)


def walk(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield path, k, v
            yield from walk(v, f"{path}/{k}")
    elif isinstance(node, list):
        for v in node:
            yield from walk(v, path + "/[]")


def test_no_clock_dependent_state(page):
    v, s = page
    names = {k for _, parent, val in walk(s) if parent == "properties" and isinstance(val, dict) for k in val}
    assert not names & VIEW_TIME, names & VIEW_TIME
    for where in ("", "blocks", "health_inputs"):
        bad = example(page)
        target = bad if not where else (bad["blocks"][0] if where == "blocks" else bad["health_inputs"])
        target["status_line" if not where else "problems"] = "Running normally"
        assert refused(v, bad), where


def test_every_entry_names_its_source(page):
    ex = example(page)
    entries = list(ex["needs_you"]) + list(ex["latest"]) + list(ex["freeze"])
    hi = ex["health_inputs"]
    entries += hi["tools_failing"] + hi["agents"] + hi["readings"] + [hi["threads"]]
    for b in ex["blocks"]:
        entries.append(b)
        if b["kind"] == "factory":
            entries += [i for i in b["icons"].values() if i is not None]
    for e in entries:
        assert "source" in e, e
    v, _ = page
    for key in ("latest", "freeze", "needs_you"):
        bad = example(page)
        del bad[key][0]["source"]
        assert refused(v, bad), key


def test_latest_is_newest_first_and_freeze_has_an_end(page):
    v, _ = page
    ex = example(page)
    ats = [e["at"] for e in ex["latest"]]
    assert ats == sorted(ats, reverse=True)
    assert {e["type"] for e in ex["latest"]} == {"release", "change", "announcement"}
    bad = copy.deepcopy(ex)
    del bad["freeze"][0]["ends_at"]
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["freeze"][0]["holds"] = []
    assert refused(v, bad)
    ok = copy.deepcopy(ex)
    ok["published"]["artifact"] = "example-page-artifact"
    assert not refused(v, ok)


def test_docs_describe_the_contract():
    formats = (ROOT / "docs" / "formats.md").read_text()
    assert "| Control page data | `status/page.json` | the orchestrator (`status rebuild`) | `page.json` |" in formats
    assert "## Control page data" in formats
    cli = (ROOT / "docs" / "cli.md").read_text()
    assert "`status rebuild [--only waiting,agents,schedules,tools,flow,releases,page]`" in cli
    part = cli[cli.index("- `page.json` (control page"):]
    part = part[:part.index("\n")]
    for words in ("written last", "never a state that depends on the clock", "`readable: false`",
                  "never \"ok\"", "`published`"):
        assert words in part, words


def test_goal_ring_knows_which_way_the_goal_runs(page):
    v, s = page
    ex = example(page)
    goal = ex["blocks"][0]["goal"]
    assert goal["better"] == "higher"
    lower = copy.deepcopy(ex)
    lower["blocks"][0]["goal"].update({"goal": "G2", "value": 2, "target": 1, "better": "lower"})  # '< 1 day', behind
    assert not refused(v, lower)
    unreadable = copy.deepcopy(ex)
    unreadable["blocks"][0]["goal"]["better"] = None  # target can't be read: the ring makes no claim
    assert not refused(v, unreadable)
    for bad_value in ("sideways", ">="):
        bad = copy.deepcopy(ex)
        bad["blocks"][0]["goal"]["better"] = bad_value
        assert refused(v, bad), bad_value
    bad = copy.deepcopy(ex)
    del bad["blocks"][0]["goal"]["better"]
    assert refused(v, bad)
    desc = s["properties"]["blocks"]["items"]["oneOf"][0]["properties"]["goal"]["anyOf"][0]["properties"]["better"]["description"]
    assert "read_target" in desc and "null" in desc


def test_urgent_icon_is_an_urgent_approval(page):
    v, s = page
    icon = s["properties"]["needs_you"]["items"]["oneOf"][0]["properties"]["icon"]["description"]
    assert "blocks an incident" in icon and "urgency now" in icon
    ex = example(page)
    n = next(i for i, e in enumerate(ex["needs_you"]) if e["group"] == "doable" and e["kind"] == "approval")
    ok = copy.deepcopy(ex)
    ok["needs_you"][n]["icon"] = "urgent"  # an approval asked with urgency now, blocking no incident
    assert not refused(v, ok)
    formats = (ROOT / "docs" / "formats.md").read_text()
    assert "approval whose request has urgency `now`" in formats


def test_no_owner_name_in_the_contract():
    texts = [(SCHEMAS / "page.json").read_text()]
    formats = (ROOT / "docs" / "formats.md").read_text()
    texts.append(formats[formats.index("## Control page data"):formats.index("## Plans approved on a card")])
    cli = (ROOT / "docs" / "cli.md").read_text()
    part = cli[cli.index("- `page.json` (control page"):]
    texts.append(part[:part.index("\n")])
    for text in texts:
        assert "Puspesh" not in text  # product files say "the owner"
