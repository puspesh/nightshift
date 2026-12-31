"""beads T1: a task store with a local database, its home, generations, journal and confirm (beads v1, check 1).

docs/adapters.md describes the home, the names and order, coverage, gaps, the write steps, confirming, restore,
readers and the other writers once, and docs/config.md the two options; the manifest, journal entry and confirm
file schemas take the valid examples and refuse broken ones; the confirm default is the owner's choice
(a second session confirms); the validator refuses a task store home in a public repo or in no repo.
No adapter code is here (T2). Everything here is made up.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]  # nightshift-core/
sys.path.insert(0, str(ROOT / "tests" / "validate"))

from nslib import validate as v  # noqa: E402
from t6_project import good_spec, write_project  # noqa: E402

ADAPTERS = (ROOT / "docs" / "adapters.md").read_text()
CONFIG = (ROOT / "docs" / "config.md").read_text()
STORE = "schemas/adapters/task-store.schema.json"
VENDORS = re.compile(r"(?i)\bbeads\b|\bbd\b|dolt|github|vercel")

GEN = "L2-E20261231T061500Zk3p9-S4-a1b2c3d4"
PARENT = "L2-E20261231T061500Zk3p9-S3-e5f6a7b8"
SHA = "0" * 63 + "1"
MANIFEST = {
    "generation": GEN, "lead_number": 2, "epoch": "20261231T061500Zk3p9", "seq": 4, "parent": PARENT,
    "covers": 4, "replayed": None, "head": "made-up-head-7", "written_at": "2026-12-31T06:15:30Z", "hash": SHA,
    "files": [{"name": "backup.tgz", "size": 115000, "sha256": SHA}, {"name": "tasks.jsonl", "size": 2048, "sha256": SHA}],
}
ENTRY = {
    "entry": GEN, "lead_number": 2, "epoch": "20261231T061500Zk3p9", "seq": 4, "operation": "update",
    "task": "api/v1/T2", "actor": "lead", "at": "2026-12-31T06:15:20Z",
    "base": {"generation": PARENT, "seq": 3}, "fields": {"stage": "review"},
}
CONFIRM = {"generation": GEN, "role": "steward", "at": "2026-12-31T06:20:00Z", "result": "ok"}


def registry():
    files = list((ROOT / "schemas").rglob("*.json")) + [ROOT / "registry" / "effect.schema.json"]
    docs = [json.loads(p.read_text()) for p in files]
    return referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])


def validator(rel, pointer=""):
    schema = json.loads((ROOT / rel).read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator({"$ref": schema["$id"] + pointer}, registry=registry())


def ok(rel, pointer, doc):
    return list(validator(rel, pointer).iter_errors(doc)) == []


def section(text, start, stop="\n## "):
    return text.split(start, 1)[1].split(stop, 1)[0]


# ---- the docs -----------------------------------------------------------------------------------------

STORE_DOC = section(ADAPTERS, "### A store with a local database", "\n### The `beads` adapter")


@pytest.mark.parametrize("part", ["**Names and order.**", "**Coverage.**", "**Gaps.**", "**One write, step by step.**",
                                  "**Confirming a write**", "**Restore.**", "**Readers**", "**Other writers.**",
                                  "**Home in a repo.**"])
def test_adapters_md_describes_each_part_once(part):
    assert ADAPTERS.count(part) == 1 and part in STORE_DOC


def test_the_write_has_its_nine_steps_in_order():
    steps = section(STORE_DOC, "**One write, step by step.**", "**Confirming a write**")
    numbers = [int(m) for m in re.findall(r"^(\d+)\. ", steps, re.M)]
    assert numbers == list(range(1, 10))
    for word in ("write lock", "lead number against agents.json", "`base`", "`.part`", "lead number again",
                 "Write to the database", "`manifest.json` last", "confirm", "conflicts"):
        assert word in steps, word


def test_names_order_coverage_and_restore_are_the_designs():
    assert "task-store/gen/L<lead number>-E<epoch>-S<seq>-<nonce>/" in STORE_DOC
    assert "task-store/journal/L<lead number>-E<epoch>-S<seq>-<nonce>.json" in STORE_DOC
    assert "lead number, then epoch, then seq" in STORE_DOC
    assert "never by a container's clock" in STORE_DOC
    assert "`replayed`" in STORE_DOC and "listed, never replayed" in STORE_DOC
    assert "first missing seq" in STORE_DOC and "never applied, never dropped" in STORE_DOC
    assert "thrown away and rebuilt" in STORE_DOC and "fall back to the next older good one" in STORE_DOC
    assert "`agents raise-lead`" in STORE_DOC and "new epoch" in STORE_DOC


def test_the_confirm_default_is_a_second_session_described_once():
    confirm = section(STORE_DOC, "**Confirming a write**", "**Restore.**")
    assert "`second_session` (default)" in confirm and "`wait_15s`" in confirm
    assert "the orchestrator or the steward, never the writing lead" in confirm
    assert "`task-store/confirm/<generation>-<role>.json`" in confirm
    assert "up to 2 minutes" in confirm and "\"saved, not confirmed\" with exit 0 and `confirmed: false`" in confirm
    assert "never by a message per write" in confirm
    assert "`tasks list` and `tasks get`" in confirm and "status file counts" in confirm
    assert "health item" in confirm and "never dropped silently" in confirm
    # Described once: the other docs point to it rather than repeat it.
    assert ADAPTERS.count("task-store/confirm/") == 1 and "task-store/confirm/" not in CONFIG
    store = json.loads((ROOT / "schemas/config/nightshift.schema.json").read_text())
    conf = store["properties"]["services"]["additionalProperties"]["oneOf"][2]["properties"]["confirm"]
    assert conf["default"] == "second_session" and conf["enum"] == ["second_session", "wait_15s"]


def test_config_md_describes_home_and_confirm_once():
    part = section(CONFIG, "### The task store's options", "\n## ")
    assert CONFIG.count("### The task store's options") == 1
    assert "`home` is `project_files` (the default) or the name of a repo in `repos`" in part
    assert "`confirm` is when a write counts as done: `second_session` (the default" in part
    assert "docs/adapters.md describes both once" in part


def test_the_generic_part_names_no_vendor():
    assert not VENDORS.search(STORE_DOC)
    assert not VENDORS.search(section(CONFIG, "### The task store's options", "\n## "))
    assert not VENDORS.search((ROOT / STORE).read_text())


# ---- the schemas --------------------------------------------------------------------------------------


def test_the_examples_validate():
    assert ok(STORE, "#/$defs/generation_manifest", MANIFEST)
    assert ok(STORE, "#/$defs/journal_entry", ENTRY)
    assert ok(STORE, "#/$defs/confirm_file", CONFIRM)


def test_a_manifest_after_a_restore_names_what_it_replayed():
    after = {**MANIFEST, "replayed": {"line": "L1-E20261230T090000Zq7w2", "seq": 6}}
    assert ok(STORE, "#/$defs/generation_manifest", after)
    assert ok(STORE, "#/$defs/generation_manifest", {**MANIFEST, "parent": None})  # a store's first


@pytest.mark.parametrize("change", [
    {"generation": "gen-4"}, {"seq": 0}, {"hash": "abc"}, {"files": []}, {"replayed": {"line": "L1", "seq": 6}},
    {"files": [{"name": "backup.tgz", "size": 1, "sha256": SHA}, {"name": "../x", "size": 1, "sha256": SHA}]},
    {"note": "free text"},
])
def test_a_broken_manifest_is_refused(change):
    assert not ok(STORE, "#/$defs/generation_manifest", {**MANIFEST, **change})


@pytest.mark.parametrize("missing", ["parent", "covers", "replayed", "hash", "head", "files"])
def test_a_manifest_needs_every_field(missing):
    assert not ok(STORE, "#/$defs/generation_manifest", {k: v for k, v in MANIFEST.items() if k != missing})


def test_a_journal_entry_carries_its_base():
    assert not ok(STORE, "#/$defs/journal_entry", {k: v for k, v in ENTRY.items() if k != "base"})
    assert not ok(STORE, "#/$defs/journal_entry", {**ENTRY, "base": None})  # only a create has none
    create = {**ENTRY, "operation": "create", "base": None, "fields": {"title": "Made-up task"}}
    assert ok(STORE, "#/$defs/journal_entry", create)
    assert not ok(STORE, "#/$defs/journal_entry", {**create, "base": {"generation": PARENT, "seq": 3}})
    assert not ok(STORE, "#/$defs/journal_entry", {**ENTRY, "operation": "delete"})


def test_a_confirm_file_is_by_a_second_session_and_a_bad_one_says_why():
    assert not ok(STORE, "#/$defs/confirm_file", {**CONFIRM, "role": "lead"})
    assert not ok(STORE, "#/$defs/confirm_file", {**CONFIRM, "result": "bad"})
    assert ok(STORE, "#/$defs/confirm_file", {**CONFIRM, "result": "bad", "problems": ["tasks.jsonl hash differs"]})


@pytest.mark.parametrize("store,good", [
    ({"adapter": "files"}, True),
    ({"adapter": "files", "home": "project_files", "confirm": "second_session"}, True),
    ({"adapter": "files", "confirm": "wait_15s"}, True),
    ({"adapter": "files", "confirm": "wait_5s"}, False),
    ({"adapter": "files", "home": "Not A Name"}, False),
])
def test_the_task_store_config(store, good):
    doc = good_spec()["nightshift"]
    doc["services"]["task_store"] = store
    assert ok("schemas/config/nightshift.schema.json", "", doc) is good


# ---- the validator ------------------------------------------------------------------------------------


def findings(ns_root, store, visibility=None):
    spec = good_spec()
    spec["nightshift"]["services"]["task_store"] = store
    if visibility:
        spec["nightshift"].setdefault("repo_settings", {})
        for repo in spec["nightshift"].get("repos") or []:
            spec["nightshift"]["repo_settings"][repo] = {"address": f"example-owner/{repo}", "visibility": visibility}
    return [f for f in v.validate(write_project(ns_root, spec))["findings"] if "task_store" in f["message"]]


def test_a_project_files_home_passes(ns_root):
    assert findings(ns_root, {"adapter": "files", "home": "project_files"}) == []
    assert findings(ns_root, {"adapter": "files"}) == []


def test_a_private_repo_home_passes(ns_root):
    repo = good_spec()["nightshift"]["repos"][0]
    assert findings(ns_root, {"adapter": "files", "home": repo}, visibility="private") == []


def test_a_public_repo_home_is_refused(ns_root):
    repo = good_spec()["nightshift"]["repos"][0]
    [f] = findings(ns_root, {"adapter": "files", "home": repo}, visibility="public")
    assert f["rule"] == "repos" and "public" in f["message"]


def test_a_home_in_no_repo_is_refused(ns_root):
    [f] = findings(ns_root, {"adapter": "files", "home": "elsewhere"})
    assert f["rule"] == "repos" and "neither project_files nor a repo" in f["message"]
    spec = good_spec()
    spec["nightshift"]["repos"] = []
    spec["nightshift"].pop("repo_settings", None)
    spec["nightshift"]["services"]["task_store"] = {"adapter": "files", "home": "app"}
    found = v.validate(write_project(ns_root, copy.deepcopy(spec)))["findings"]
    assert any("neither project_files nor a repo" in f["message"] for f in found)
