"""host v1 T4 (acceptance check 4): after a rollback.

The freeze a rollback starts when the host holds deploys (``hold_after_rollback``): from the rollback's own
done event, before any announcement, until a promote is done, and never for the rollback itself. The lead's
steps after it (roles/lead.md), the orchestrator's announcement holding the merge effect, the other leads'
``reverted`` marks in their own current run records, logs saved when the host keeps them under a day, host
readings in status.json, and the steward's deploy check against the fake host behind the local relay.
Without node the relay tests fail, never skip. Every name, secret and address here is made up.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CORE / "tests" / "effects"))

from effects_support import HASH_A, HASH_B, NIGHTSHIFT, NOW, Ctx, Project, fake_adapter  # noqa: E402,F401
from test_precheck import (ONE_MERGE, SECRETS, STATUS, Site, broken, local, md)  # noqa: E402,F401

from nslib import NotEnabled, NotFound, Refused, UsageError, announce, effects, host, ledger, records, status, steward  # noqa: E402

SITE = {"kind": "site", "name": "site", "url": "https://example.com"}
MERGE_KEY = "repo=app,pr=42,head_commit=9f8e7d6"
LEADS = {"dev-lead": "dev", "web-lead": "web"}


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# Two factories on one site target: dev (which rolls back) and web

class World:
    def __init__(self, root: Path):
        self.root = root
        self.project = Project(root)
        self.project.set_factory({"targets": [SITE]})
        web = root / "factories" / "web"
        shutil.copytree(root / "factories" / "dev" / "type", web / "type")
        (web / "factory.yaml").write_text(records.dump_yaml({"factory": "web", "targets": [SITE]}))
        cfg = {**NIGHTSHIFT, "factories": ["dev", "web"]}
        (root / "nightshift.yaml").write_text(records.dump_yaml(cfg))
        (root / "status").mkdir(exist_ok=True)
        agents = [{"role": "orchestrator", "kind": "orchestrator", "factory": None, "thread": "coordinator",
                   "model": "opus", "standing": True, "state": "running", "last_seen": "2026-12-30T09:00:00Z",
                   "lead_number": 1}]
        agents += [{"role": r, "kind": "lead", "factory": f, "thread": f"cmsg_01Example{f.title()}", "model": "opus",
                    "standing": True, "state": "running", "last_seen": "2026-12-30T09:00:00Z", "lead_number": 1}
                   for r, f in LEADS.items()]
        agents += [{"role": "reviewer", "kind": "reviewer", "factory": "dev", "thread": "cmsg_01ExampleRev",
                    "model": "fable", "standing": False, "state": "running", "last_seen": "2026-12-30T09:00:00Z"}]
        (root / "status" / "agents.json").write_text(json.dumps({"agents": agents}))
        self.minute = 0

    def ctx(self, role):
        self.minute += 1  # each step a minute later, so the ledger's order is plain
        return Ctx(self.root, role, NOW + timedelta(minutes=self.minute))

    def approval(self, factory, hash=HASH_A):
        ident, _ = ledger.append(Ctx(self.root, "orchestrator", NOW), "approval", factory=factory,
                                 source={"kind": "card", "id": f"decision-{self.minute}"}, hash=hash,
                                 fields={"request": "dev-lead-20261230T090000Z-req1", "for": "effect",
                                         "approved_by": "owner", "policy_hash": HASH_A})
        return ident

    def intent(self, effect_type, key, factory="dev", role=None):
        role = role or next(r for r, f in LEADS.items() if f == factory)
        return effects.cli(["intent", effect_type, "--factory", factory, "--key", key, "--content-hash", HASH_A,
                            "--approval", self.approval(factory)], self.ctx(role))

    def done(self, intent_id, role="dev-lead", **evidence):
        argv = ["done", intent_id] + [a for k, v in (evidence or {"note": "done"}).items() for a in ("--set", f"{k}={v}")]
        return effects.cli(argv, self.ctx(role))["event"]

    def rollback(self, frm="dpl-0002", to="dpl-0001"):
        i = self.intent("rollback_previous", f"target=site,from_deploy={frm},to_deploy={to}")["intent"]
        return self.done(i, live=to)

    def promote(self, deploy="dpl-0003"):
        i = self.intent("promote", f"target=site,deploy={deploy}")["intent"]
        return self.done(i, live=deploy)

    def merge(self, factory="dev", key=MERGE_KEY):
        return self.intent("merge_code_pr", key, factory=factory)


@pytest.fixture
def world(ns_root, fake_adapter, monkeypatch):
    monkeypatch.setattr(effects, "_holds_after_rollback", lambda ctx, factory: True)
    return World(ns_root)


def frozen(fn):
    with pytest.raises(Refused) as exc:
        fn()
    assert exc.value.code == 3 and exc.value.name == "frozen"
    return exc.value


# --------------------------------------------------------------------------
# The freeze

def test_a_merge_is_frozen_from_the_rollbacks_done_event_before_any_announcement(world):
    assert world.merge(key="repo=app,pr=41,head_commit=1a2b3c4")["intent"]  # before the rollback: fine
    done = world.rollback()
    assert not announce.all_announcements(world.root, NOW + timedelta(hours=1))  # nothing announced yet
    err = frozen(world.merge)
    assert err.result == {"rollback": done, "target": "site"} and done in str(err)
    assert not [e for e in ledger.events(world.root, kind="intent") if e.get("key_fields", {}).get("pr") == 42]


def test_every_factory_on_the_target_is_frozen(world):
    world.rollback()
    frozen(lambda: world.merge(factory="web"))


def test_a_factory_on_another_target_is_not_frozen(world):
    (world.root / "factories" / "web" / "factory.yaml").write_text(records.dump_yaml(
        {"factory": "web", "targets": [{"kind": "site", "name": "shop", "url": "https://shop.example.com"}]}))
    world.rollback()
    assert world.merge(factory="web")["intent"]


def test_the_promotes_done_event_ends_the_freeze(world):
    world.rollback()
    frozen(world.merge)
    world.promote()
    assert world.merge()["intent"]


def test_a_promote_intent_alone_does_not_end_it(world):
    world.rollback()
    world.intent("promote", "target=site,deploy=dpl-0003")
    frozen(world.merge)


def test_a_second_rollback_after_the_promote_freezes_again(world):
    world.rollback()
    world.promote()
    world.rollback(frm="dpl-0003", to="dpl-0002")
    frozen(world.merge)


def test_a_freeze_never_holds_the_rollback_itself_nor_the_promote(world):
    world.rollback()
    assert world.intent("rollback_previous", "target=site,from_deploy=dpl-0001,to_deploy=dpl-0000")["intent"]
    assert world.intent("promote", "target=site,deploy=dpl-0004")["intent"]


def test_an_owners_rollback_by_hand_freezes_too(world):
    i = world.intent("rollback_previous", "target=site,from_deploy=dpl-0002,to_deploy=dpl-0001",
                     role="orchestrator")["intent"]
    effects.cli(["done-by-owner", i, "--source", "message:owner-msg-1"], world.ctx("orchestrator"))
    frozen(world.merge)


def test_no_freeze_when_the_host_does_not_hold_after_rollback(world, monkeypatch):
    monkeypatch.setattr(effects, "_holds_after_rollback", lambda ctx, factory: False)
    world.rollback()
    assert world.merge()["intent"]


def test_the_hold_is_read_from_the_host_adapters_manifest(ns_root):
    """The fake host declares hold_after_rollback false; a factory with no host holds nothing."""
    Project(ns_root)
    assert effects._holds_after_rollback(Ctx(ns_root, "dev-lead"), "dev") is False
    cfg = {**NIGHTSHIFT, "services": {**NIGHTSHIFT["services"], "host": "fake"}}
    (ns_root / "nightshift.yaml").write_text(records.dump_yaml(cfg))
    assert effects._holds_after_rollback(Ctx(ns_root, "dev-lead"), "dev") is False  # the manifest's own value


def adapters_in(tmp_path, monkeypatch, *files):
    """The adapter search pointed at a folder holding only these files."""
    base = tmp_path / "only-these"
    base.mkdir()
    for name in files:
        (base / name).parent.mkdir(parents=True)
        (base / name).write_text("adapter: fake\n")
    monkeypatch.setattr(effects._adapters, "search_dirs", lambda role: [base / role])


def test_a_host_adapter_with_only_its_manifest_has_no_hooks_so_a_rollback_is_recorded(ns_root, tmp_path, monkeypatch):
    """A host is reached through the relay (docs/adapters.md): its folder may hold only adapter.yaml."""
    w = World(ns_root)
    cfg = {**NIGHTSHIFT, "factories": ["dev", "web"], "services": {**NIGHTSHIFT["services"], "host": "fake"}}
    (ns_root / "nightshift.yaml").write_text(records.dump_yaml(cfg))
    assert w.rollback() and w.promote()  # with the shipped fake host, which has no adapter.py
    adapters_in(tmp_path, monkeypatch, "host/fake/adapter.yaml")
    assert effects.load_adapter(Ctx(ns_root, "dev-lead"), "dev", {"through": {"role": "host"}}) is None


@pytest.mark.parametrize("role,files", [("code_host", ["code_host/fake/adapter.yaml"]), ("code_host", []), ("host", [])])
def test_any_other_adapter_without_its_code_still_exits_9(ns_root, tmp_path, monkeypatch, role, files):
    """A code host with only a manifest, and an adapter with no folder: never a silent loss of the hooks."""
    Project(ns_root)
    cfg = {**NIGHTSHIFT, "services": {**NIGHTSHIFT["services"], "host": "fake", "code_host": "fake"}}
    (ns_root / "nightshift.yaml").write_text(records.dump_yaml(cfg))
    adapters_in(tmp_path, monkeypatch, *files)
    with pytest.raises(NotEnabled) as exc:
        effects.load_adapter(Ctx(ns_root, "dev-lead"), "dev", {"through": {"role": role}})
    assert exc.value.code == 9


def test_ns_reports_the_rollback_freeze_with_exit_3(world, capsys):
    import ns
    done = world.rollback()
    code = ns.main(["--root", str(world.root), "--now", iso(NOW + timedelta(hours=1)), "--role", "dev-lead",
                    "effect", "intent", "merge_code_pr", "--factory", "dev", "--key", MERGE_KEY,
                    "--content-hash", HASH_A, "--approval", world.approval("dev")])
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out["error"]["code"] == "frozen" and out["rollback"] == done


# --------------------------------------------------------------------------
# The lead's steps, and the orchestrator's announcement

LEAD_MD = (CORE / "skill" / "nightshift-core" / "roles" / "lead.md").read_text(encoding="utf-8")


def request(world, role, factory, **fields):
    base = {"short": "Rollback follow-up", "factory": factory, "why": "The site was rolled back.",
            "deadline": None, "safe_default": "none", "blocks": []}
    return records.write_record(world.ctx(role), "request", {**base, **fields})


def test_roles_lead_md_lists_the_steps_after_a_rollback():
    step = LEAD_MD.split("- **Rolling back.**", 1)[1].split("\n- **", 1)[0]
    for words in ("hold_after_rollback", "`blocked: frozen`", "never holds `rollback_previous`", "`ask-orchestrator`",
                  "urgency `now`", "deploys frozen until promote", "only the orchestrator sends announcements",
                  "other factories' merges", "one `todo` request", "merge the fix or a revert, then promote it",
                  "your current run record", "You write no other lead's record", "`log_retention` under a day",
                  "`incident add --logs file:...`"):
        assert words in step, words
    marks = LEAD_MD.split("- **Your merges were rolled back.**", 1)[1].split("\n- **", 1)[0]
    assert "`reverted`" in marks and "Never edit the earlier run" in marks


def test_the_lead_asks_once_for_the_announcement_and_raises_one_promote_to_do(world):
    done = world.rollback()
    ask = request(world, "dev-lead", "dev", kind="ask-orchestrator", urgency="now", topic=f"freeze:site:{done}",
                  question=f"Announce 'deploys frozen until promote' to every factory on site, holding merge_code_pr. "
                           f"Rollback {done}; other factories' merges in the rolled-back deploy: web run "
                           "web-lead-20261230T080000Z-ab12.")
    todo = request(world, "dev-lead", "dev", kind="todo", urgency="now", what="Merge the fix or a revert, then promote it.",
                   useful_until=None)
    asks = [records.read(world.root / r["path"])[0] for r in (ask, todo)]
    assert [(a["kind"], a["urgency"]) for a in asks] == [("ask-orchestrator", "now"), ("todo", "now")]
    assert done in asks[0]["question"] and "web" in asks[0]["question"]
    # Only the orchestrator sends announcements.
    with pytest.raises(Refused):
        announce.send(world.ctx("dev-lead"), audience="factory:web", text="Deploys frozen until promote.",
                      why="A rollback.", urgency="urgent", expires=iso(NOW + timedelta(days=1)),
                      holds=["merge_code_pr"])


def test_the_orchestrators_announcement_holds_the_merge_effect(world):
    world.rollback()
    for audience in ("factory:dev", "factory:web"):
        announce.send(world.ctx("orchestrator"), audience=audience, text="Deploys frozen until promote.",
                      why="A rollback on site.", urgency="urgent", expires=iso(NOW + timedelta(days=1)),
                      holds=["merge_code_pr"])
    world.promote()  # the ledger freeze ends, the announcement still holds until the orchestrator ends it
    err = frozen(lambda: world.merge(factory="web"))
    assert "announcement" in err.result


# --------------------------------------------------------------------------
# Reverted marks: each lead marks its own runs, in its current run record

RUN = {"policy_hash": HASH_A, "trigger": {"kind": "request", "at": "2026-12-30T08:00:00Z"}, "timeline": [],
       "decisions": [], "ledger_events": [], "lessons": [], "result": None}


def run_record(world, role, factory, closed=False):
    out = records.write_record(world.ctx(role), "run-record", {**RUN, "factory": factory}, factory=factory,
                               lead_number=1)
    if closed:
        records.append_run(world.ctx(role), out["id"], {"result": "done", "result_note": "merged #41"}, lead_number=1)
    return out["id"], world.root / out["path"]


def test_a_lead_marks_its_own_earlier_run_reverted_in_its_current_run(world):
    done = world.rollback()
    earlier, earlier_path = run_record(world, "web-lead", "web", closed=True)
    before = earlier_path.read_bytes()
    current, current_path = run_record(world, "web-lead", "web")
    out = records.append_run(world.ctx("web-lead"), current, {"reverted": {"run": earlier, "by": done}}, lead_number=1)
    assert out["added"] == {"reverted": 1}
    assert records.read(current_path)[0]["reverted"] == [{"run": earlier, "by": done}]
    assert earlier_path.read_bytes() == before  # the closed run is never touched
    assert records.reverted_marks(world.root, earlier) == [{"run": earlier, "by": done, "in": current}]
    assert records.reverted_marks(world.root, current) == []


def test_a_mark_naming_another_leads_run_is_refused(world):
    done = world.rollback()
    theirs, _ = run_record(world, "dev-lead", "dev", closed=True)
    mine, path = run_record(world, "web-lead", "web")
    before = path.read_bytes()
    with pytest.raises(Refused, match="only its own runs"):
        records.append_run(world.ctx("web-lead"), mine, {"reverted": [{"run": theirs, "by": done}]}, lead_number=1)
    assert path.read_bytes() == before
    with pytest.raises(Refused):  # and no lead writes another's run record at all
        records.append_run(world.ctx("web-lead"), theirs, {"timeline": [{"at": "2026-12-30T10:00:00Z", "note": "x"}]},
                           lead_number=1)


def test_a_mark_citing_an_event_that_is_not_a_rollbacks_done_is_refused(world):
    rollback_intent = world.intent("rollback_previous", "target=site,from_deploy=dpl-0002,to_deploy=dpl-0001")["intent"]
    promote_done = world.promote()
    earlier, _ = run_record(world, "web-lead", "web", closed=True)
    current, path = run_record(world, "web-lead", "web")
    for by in (rollback_intent, promote_done, "dev-lead-20261230T000000Z-zz99"):
        with pytest.raises(Refused, match="not a rollback's done event"):
            records.append_run(world.ctx("web-lead"), current, {"reverted": [{"run": earlier, "by": by}]},
                               lead_number=1)
    assert "reverted" not in records.read(path)[0] or not records.read(path)[0]["reverted"]


def test_a_mark_must_be_run_and_by(world):
    done = world.rollback()
    current, _ = run_record(world, "web-lead", "web")
    for bad in ({"run": current, "by": done}, {"run": "web-lead-20261230T000000Z-zz99", "by": done},
                {"run": current}, "web-lead-20261230T000000Z-zz99"):
        with pytest.raises((UsageError, NotFound)):
            records.append_run(world.ctx("web-lead"), current, {"reverted": [bad]}, lead_number=1)


def test_the_run_record_schema_and_formats_name_the_field():
    schema = json.loads((CORE / "schemas" / "records" / "run-record.json").read_text())
    assert schema["properties"]["reverted"]["items"]["required"] == ["run", "by"]
    formats = (CORE / "docs" / "formats.md").read_text()
    assert "Its optional `reverted` list" in formats


# --------------------------------------------------------------------------
# Through the fake host: logs, readings and the steward's deploy check

@pytest.fixture
def site(ns_root, local, monkeypatch):
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(host, "_code_log", lambda ctx, factory: ONE_MERGE)
    return Site(ns_root, local)


def steward_ctx(root, now="2026-12-31T11:00:00Z"):
    return records.make_ctx(root, role="steward", now=records.parse_time(now), command="steward check")


def deploy_flags(root, since=None):
    checks, flags, _ = steward.run_checks(steward_ctx(root), only=["deploys"], since=since)
    return checks[0], flags


def record_merge(site, commit):
    """A merge recorded done, its evidence naming the commit as merge_sha (what the steward reads)."""
    site.n += 1
    rid = f"dev-lead-20261231T0{site.n}0000Z-mg{site.n:02d}"
    md(site.root / "ledger" / "2026-12" / f"{rid}.md",
       {"written_at": "2026-12-31T09:50:00Z", "id": rid, "role": "dev-lead", "kind": "done", "factory": "dev",
        "effect_type": "merge_code_pr", "effect_id": f"intent-x{site.n}", "evidence": {"merge_sha": commit}})


def record_change(site, effect_type, key_fields):
    site.n += 1
    iid, did = f"dev-lead-20261231T1{site.n}0000Z-in{site.n:02d}", f"dev-lead-20261231T1{site.n}0100Z-dn{site.n:02d}"
    md(site.root / "ledger" / "2026-12" / f"{iid}.md",
       {"written_at": "2026-12-31T10:10:00Z", "id": iid, "role": "dev-lead", "kind": "intent", "factory": "dev",
        "effect_type": effect_type, "effect_id": iid, "effect_key": "x", "key_fields": key_fields})
    md(site.root / "ledger" / "2026-12" / f"{did}.md",
       {"written_at": "2026-12-31T10:11:00Z", "id": did, "role": "dev-lead", "kind": "done", "factory": "dev",
        "effect_type": effect_type, "effect_id": iid, "effect_key": "x", "evidence": {"note": "done"}})
    return did


SHA_1, SHA_2 = "1a2b3c4d" * 5, "5e6f7a8b" * 5
SINCE = "2026-12-31T10:30:00Z"


def two_hex_deploys(site):
    """Two more production deploys after SINCE, with full commit ids as a real host gives them."""
    site.relay.set_time("2026-12-31T10:31:00Z")
    a = site.relay.fake("deploy", target="site", commit=SHA_1)["ok"]
    site.relay.set_time("2026-12-31T10:32:00Z")
    b = site.relay.fake("deploy", target="site", commit=SHA_2)["ok"]
    return a, b


def test_the_steward_flags_a_deploy_with_no_merge_event(site):
    a, b = two_hex_deploys(site)
    record_merge(site, SHA_1)
    entry, flags = deploy_flags(site.root, since=SINCE)
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == [f"deploy {b} of site has no merge or rollback event"]
    assert flags[0]["factory"] == "dev" and SHA_2 in flags[0]["evidence"]
    record_merge(site, SHA_2[:12])  # a shorter id in the ledger matches as a prefix, as in the commits check
    entry, flags = deploy_flags(site.root, since=SINCE)
    assert entry["result"] == "pass" and flags == []


def test_the_steward_flags_a_rollback_with_no_rollback_event(site):
    a, b = two_hex_deploys(site)
    record_merge(site, SHA_1)
    record_merge(site, SHA_2)
    site.relay.set_time("2026-12-31T10:40:00Z")
    assert site.relay.fake("rollback", target="site", to=a, key="example-rollback-key")["ok"]
    entry, flags = deploy_flags(site.root, since=SINCE)
    assert [f["what"] for f in flags] == [f"a rollback of site to {a} has no rollback_previous event"]
    record_change(site, "rollback_previous", {"target": "site", "from_deploy": b, "to_deploy": a})
    entry, flags = deploy_flags(site.root, since=SINCE)
    assert entry["result"] == "pass" and flags == []


def test_the_steward_skips_the_check_with_no_relay_or_no_host(ns_root):
    Project(ns_root)
    entry, flags = deploy_flags(ns_root)
    assert entry["result"] == "skipped" and "no relay block" in entry["detail"] and flags == []


def test_a_relay_the_steward_cannot_read_is_one_flag(site, monkeypatch):
    monkeypatch.delenv("RELAY_DEPLOYS_TOKEN")
    entry, flags = deploy_flags(site.root)
    assert entry["result"] == "flag" and len(flags) == 1 and "couldn't read the host's deploys" in flags[0]["what"]


def test_the_deploys_check_is_a_core_check_and_documented():
    assert "deploys" in steward.CHECKS and steward.RUNNERS["deploys"] is steward.check_deploys
    assert "- **`deploys`**" in (CORE / "skill" / "nightshift-core" / "roles" / "steward.md").read_text()
    assert "- `deploys`:" in (CORE / "docs" / "cli.md").read_text()


def test_logs_of_the_rolled_back_deploy_are_readable_while_the_host_keeps_them(site):
    """The fake host keeps logs 1h (under a day): the lead reads them now and saves them as a file source."""
    from nslib import adapters
    folder = next(d / "fake" for d in adapters.search_dirs("host") if (d / "fake" / "adapter.yaml").is_file())
    assert adapters.manifest(folder)["capabilities"]["log_retention"] == "1h"
    site.relay.fake("log", deploy="dpl-0002", text="made-up error line")
    broken(site)
    assert site.precheck()["answer"] == "yes"
    assert site.relay.fake("rollback", target="site", to="dpl-0001", key="example-rollback-key")["ok"]
    lines = host.logs(Ctx(site.root, "dev-lead"), "dev", "dpl-0002")
    assert lines["trust"] == "untrusted" and [x["text"] for x in lines["lines"]] == ["made-up error line"]
    site.relay.set_time("2026-12-31T12:30:00Z")  # past the retention: gone
    assert host.logs(Ctx(site.root, "dev-lead"), "dev", "dpl-0002")["lines"] == []


def test_a_reading_after_the_rollback_shows_the_previous_deploy_live(site):
    (site.root / "status").mkdir(exist_ok=True)
    (site.root / "status" / "agents.json").write_text(
        '{"agents": [{"role": "dev-lead", "kind": "lead", "factory": "dev", "lead_number": 1, "thread": "t-1",'
        ' "model": "opus", "lifetime": "persistent", "state": "on"}]}')
    broken(site)
    assert site.relay.fake("rollback", target="site", to="dpl-0001", key="example-rollback-key")["ok"]
    ctx = records.make_ctx(site.root, role="dev-lead", now=records.parse_time("2026-12-31T10:08:00Z"),
                           command="status write")
    body = site.root / "body.json"
    body.write_text(json.dumps(STATUS))
    out = status.cli(["write", "--factory", "dev", "--lead-number", "1", "--from", str(body), "--host"], ctx)
    data = records.read_json(site.root / out["path"], {})
    assert data["readings"][-1]["host"] == {"target": "site", "live": "dpl-0001", "check": "pass"}


# --------------------------------------------------------------------------
# A redeploy of the same commit

def test_a_redeploy_of_the_previous_commit_is_its_own_no(site):
    site.relay.set_time("2026-12-31T10:01:00Z")
    site.relay.fake("deploy", target="site", commit="c-newest")  # dpl-0003, the same commit as dpl-0002
    site.relay.fake("setCheck", deploy="dpl-0003", result="fail")
    site.alert()
    out = site.precheck()
    assert out["answer"] == "no" and out["reason"] == "same-commit"
    assert (out["from_deploy"], out["to_deploy"]) == ("dpl-0003", "dpl-0002")
