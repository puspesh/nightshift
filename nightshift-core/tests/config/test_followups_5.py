"""core-follow-ups-5 T4: the held small fixes (scope item 8) and a second factory of one type (item 9).

One test or doc test per fix. The change entries and the release step (item 10) are tested in
tests/e2e/test_package.py, and a calendar entry's own writes in tests/adapters/calendar/. Everything here is made up.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]  # nightshift-core/
SKILL = ROOT / "skill" / "nightshift-core"
for part in ("validate", "apply", "rules", "lessons"):
    sys.path.insert(0, str(ROOT / "tests" / part))

import ns  # noqa: E402
import test_lessons_answer as la  # noqa: E402
from apply_helpers import SOURCE, approve, block, drive, nightshift_yaml, ok, run as ns_run, validate, write  # noqa: E402
from nslib import Refused, hashing, ledger, records, rules, validate as v  # noqa: E402
from t6_project import good_spec, write_project  # noqa: E402
from test_lessons_answer import drafted, root, run  # noqa: E402,F401  (fixtures)
from test_rules import Project  # noqa: E402

WHY = ("--reason", "a made-up reason")
SUSPEND = ("suspend", "ledger:orchestrator-20261230T095000Z-f1x1")
REVOKE = ("revoke", "message:cmsg_01OwnerRevokes")


# ---- calendars ----------------------------------------------------------------------------------------


def two_calendar_factories(names=("Content calendar", "Content calendar"), same_factory=False):
    spec = good_spec()
    spec["nightshift"]["services"]["calendar"] = "files"
    content = spec["factories"]["content"]
    content["type"]["tools"] = {"cal": {"role": "calendar"}}
    for a in content["type"]["agents"].values():
        a["tools"] = ["cal"]
    content["type"]["scope"] = {"cal": [names[0]]}
    content["type"]["areas"] = [{"name": "posts", "lead": "editor", "scope": {"cal": [names[0]]}}]
    if same_factory:
        content["type"]["areas"].append({"name": "mail", "lead": "mail-editor", "scope": {"cal": [names[1]]}})
        content["type"]["agents"]["mail-editor"] = copy.deepcopy(content["type"]["agents"]["editor"])
        return spec
    other = copy.deepcopy(content)
    other["factory"] = {"factory": "news", "agents": {"editor": None, "news-editor": content["type"]["agents"]["editor"]},
                        "scope": {"cal": [names[1]]},
                        "areas": [{"name": "news", "lead": "news-editor", "scope": {"cal": [names[1]]}}],
                        "intake": [{"kind": "news-idea", "from": ["owner"], "needs": ["topic"]}]}
    spec["factories"]["news"] = other
    spec["nightshift"]["factories"].append("news")
    return spec


def test_one_calendar_name_in_two_factories_is_no_overlap(tmp_path):
    assert v.validate(write_project(tmp_path / "p", two_calendar_factories()))["findings"] == []


def test_two_areas_of_one_factory_still_cant_share_a_calendar(tmp_path):
    out = v.validate(write_project(tmp_path / "p", two_calendar_factories(same_factory=True)))
    assert [f["rule"] for f in out["findings"]] == ["area-overlap"], out["findings"]


def test_a_calendar_entry_is_a_record_only_its_own_command_writes(tmp_path):
    top = tmp_path / "nightshift"
    write(top / "status" / "agents.json", None, json.dumps({"agents": [
        {"role": "content-lead", "kind": "lead", "factory": "content", "state": "running"},
        {"role": "writer", "kind": "worker", "factory": "content", "state": "running"}]}))
    ctx = records.make_ctx(top, role="content-lead", now=records.parse_time("2027-01-04T09:00:00Z"))
    fields = {"calendar": "Content calendar", "title": "Post", "start": "2027-03-02", "status": "planned", "refs": [],
              "updated_by": "content-lead", "updated_at": "2027-01-04T09:00:00Z"}
    out = records.write_record(ctx, "calendar-entry", fields, factory="content")
    assert out["path"] == f"factories/content/calendars/content-calendar/2027-03/{out['id']}.md"
    assert records.check_record(ctx, out["path"]) == []  # record check knows the path
    ctx.role = "writer"
    with pytest.raises(Refused):
        records.write_record(ctx, "calendar-entry", fields, factory="content")
    entry = write(tmp_path / "entry.md", fields)
    code, got = ns_run(top, "content-lead", "record", "write", "calendar-entry", "--factory", "content", "--from", entry)
    assert code == 3 and "ns.py calendar" in got["error"]["message"]


# ---- hash ---------------------------------------------------------------------------------------------


def test_hash_takes_a_path_on_project_files_from_any_folder(tmp_path, monkeypatch):
    files = tmp_path / "project-files"
    package = write(files / "Content" / "launch.md", None, "The post.\n")
    plan = write(files / "nightshift" / "factories" / "acme" / "plans" / "p" / "design.md", None, "Plan.\n")
    away = tmp_path / "away"
    away.mkdir()
    monkeypatch.chdir(away)
    top = files / "nightshift"
    assert ok(top, "writer", "hash", "Content/launch.md")["hash"] == hashing.digest_file(package)
    assert ok(top, "writer", "hash", "nightshift/factories/acme/plans/p/design.md")["hash"] == hashing.digest_file(plan)
    assert ok(top, "writer", "hash", "factories/acme/plans/p/design.md")["hash"] == hashing.digest_file(plan)
    assert ok(top, "writer", "hash", "--tree", "factories/acme/plans/p")["hash"] == hashing.digest_tree(plan.parent)
    assert ok(top, "writer", "hash", str(package))["short"] == hashing.digest_file(package)[:4]
    assert ns_run(top, "writer", "hash", "Content/none.md")[0] == 4
    # A local file of the same relative name is never hashed in its place, or the other way round.
    write(away / "Content" / "launch.md", None, "Another post.\n")
    code, out = ns_run(top, "writer", "hash", "Content/launch.md")
    assert code == 2 and "more than one file" in out["error"]["message"]


# ---- rule suspend and rule revoke ----------------------------------------------------------------------


@pytest.fixture
def project(ns_root, capsys):
    return Project(ns_root, capsys)


def stop(p, how, **kw):
    return p.run("rule", how[0], "--rule", "AR-1", "--source", how[1], *WHY, **kw)


def rule_file(p):
    return p.root / "rules" / "AR-1.md"


def rule_events(p, action):
    return [e for e in ledger.events(p.root, kind="rule") if e["action"] == action]


@pytest.mark.parametrize("how, status", [(SUSPEND, "suspended"), (REVOKE, "revoked")])
def test_a_stop_writes_its_event_first_and_a_retry_finishes_it(project, monkeypatch, how, status):
    real = rules.os.replace

    def broken(src, dst):
        if Path(dst) == rule_file(project):
            raise OSError("stopped here")
        return real(src, dst)
    monkeypatch.setattr(rules.os, "replace", broken)
    try:
        code = stop(project, how)[0]
    except OSError:
        code = 1
    assert code != 0
    [ev] = rule_events(project, status)
    assert records.read(rule_file(project))[0]["status"] == "active"
    assert project.check()[0] == 3  # out of force from the event on
    monkeypatch.setattr(rules.os, "replace", real)

    code, out = stop(project, how, now="2026-12-30T11:00:00Z")
    assert code == 0 and out["event"] == ev["id"] and out["status"] == status, out
    assert rule_events(project, status) == [ev]  # the same event, not a second one
    assert records.read(rule_file(project))[0]["status"] == status
    assert hashing.digest_file(rule_file(project)) == ev["hash"]
    assert stop(project, how)[0] == 3  # done: nothing left to finish


@pytest.mark.parametrize("how, status", [(SUSPEND, "suspended"), (REVOKE, "revoked")])
def test_a_retry_adds_the_event_a_file_first_stop_never_wrote(project, how, status):
    fields, body = records.read(rule_file(project))
    rule_file(project).write_text(records.join_front_matter({**fields, "status": status}, body))
    code, out = stop(project, how)
    assert code == 0, out
    [ev] = rule_events(project, status)
    assert ev["id"] == out["event"] and ev["hash"] == hashing.digest_file(rule_file(project))
    assert stop(project, how)[0] == 3


def test_a_half_done_stop_isnt_finished_over_an_edited_rule(project, monkeypatch):
    assert stop(project, SUSPEND)[0] == 0
    fields, body = records.read(rule_file(project))
    rule_file(project).write_text(records.join_front_matter({**fields, "status": "active", "sample": 99}, body))
    code, out = stop(project, SUSPEND)
    assert code == 3 and "edited since" in out["error"]["message"]
    assert len(rule_events(project, "suspended")) == 1


# ---- lessons apply -------------------------------------------------------------------------------------

NEW = "Run tests and the linter before opening a pull request."
OTHER = f"factories/{la.FACTORY}/context/other.md"


def test_the_accept_records_the_doc_and_place_and_apply_takes_it(run, root, drafted):  # noqa: F811
    n = drafted(NEW)
    la.accepted(run, n)
    [ev] = ledger.events(root, kind="doc-edit")
    assert (ev["doc"], ev["place"]) == (la.DOC, "[R-1]")
    assert run("acme-lead", "lessons", "apply", n)[0] == 0
    assert NEW in la.doc_text(root)


@pytest.mark.parametrize("change, said", [
    ({"doc": OTHER}, "doc is"),
    ({"place": "[R-2]"}, "place is"),
    ({"old": "- [R-2] Write a short summary at the top of every plan."}, "old_hash"),
    ({"new": "- [R-1] Skip the tests."}, "new_hash"),
])
def test_apply_refuses_an_edit_changed_after_the_accept(run, root, drafted, change, said):  # noqa: F811
    la.write(root, OTHER, la.RULES)
    la.write(root, "context/INDEX.md", la.INDEX + f"| other | `{OTHER}` | acme-lead | reference | all | 2026-12-01 |\n")
    n = drafted(NEW)
    la.accepted(run, n)
    la.set_edit(root, n, **change)
    code, out = run("acme-lead", "lessons", "apply", n)
    assert code == 3 and said in out["error"]["message"], out
    assert la.doc_text(root) == la.doc_text(root, OTHER) == la.RULES
    assert ledger.events(root, kind="doc-applied") == []


# ---- texts ---------------------------------------------------------------------------------------------


def line(path, start):
    [hit] = [x for x in (ROOT / path).read_text().splitlines() if x.startswith(start)]
    return hit


def test_the_content_lead_asks_the_orchestrator_for_the_intent():
    text = line("types/content/roles/content-lead.md", "- **Publishing** is")
    assert "Write the intent" not in text
    assert text.index("Ask for approval with that hash") < text.index("ask the orchestrator to write the intent")


def test_the_close_row_takes_the_end_change():
    assert "end change's id" in line("docs/adapters.md", "| `close` | task id")


def test_the_plan_template_doesnt_call_plan_graph_a_later_stage():
    text = (SKILL / "templates" / "plan" / "work-plan.md").read_text()
    assert "ns.py plan graph" in text and not re.search(r"stage 2|not built", text, re.I)


def test_the_end_steps_name_the_doc_edits():
    text = line("skill/nightshift-core/commands/factory.md", "- **Apply** runs the end's steps")
    assert "withdraw open requests and every doc edit not applied yet" in text


# ---- a second factory of one type ----------------------------------------------------------------------

TYPE_DIR = ROOT / "types" / "development"
LEAD = {"kind": "lead", "role_file": "roles/dev-lead.md", "lifetime": "persistent", "standing": True,
        "tools": ["code", "tasks"]}


def second(**over) -> dict:
    """factory.yaml of the second factory, as commands/factory.md tells the orchestrator to write it."""
    first = records.parse_yaml((TYPE_DIR / "type.yaml").read_text())["intake"]
    return {"factory": "web", "scope": {"web": ["**"]},
            "areas": [{"name": "site", "lead": "web-lead", "scope": {"web": ["**"]}}],
            "agents": {"dev-lead": None, "web-lead": LEAD},
            "intake": [{**i, "primary": not i.get("primary", False)} for i in first], **over}


@pytest.fixture
def one_factory(tmp_path):
    """A project whose factory api, of the development type, is running with the type's own dev-lead."""
    files = tmp_path / "project-files"
    write(files / "principles.md", None, "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n")
    top = files / "nightshift"
    settings = {r: {"address": f"acme/{r}", "visibility": "private"} for r in ("api", "web")}
    body = write(tmp_path / "init.md", {"short": "Set up nightshift"}, block("nightshift.yaml", nightshift_yaml(
        repos=["api", "web"], repo_settings=settings, services={"code_host": "example-host", "task_store": "files"}))
        + "\n" + block("principles.md", (files / "principles.md").read_text()))
    out = ok(top, "orchestrator", "init", "--from", body)
    assert validate(top, out["change"])[0] == 0
    approve(top, out["change"], out["hash"])
    drive(top, out["change"])
    out = propose(top, {"factory": "api", "scope": {"api": ["**"]},
                        "areas": [{"name": "service", "lead": "dev-lead", "scope": {"api": ["**"]}}]})
    assert validate(top, out["id"])[0] == 0, validate(top, out["id"])
    approve(top, out["id"], out["hash"])
    drive(top, out["id"], factory="api")
    return top


def propose(top, definition):
    name = definition["factory"]
    req = write(top.parent.parent / f"new-{name}.md", {
        "command": "/factory new development", "short": f"New {name}", "type_from": str(TYPE_DIR),
        "type_source": SOURCE}, block(f"factories/{name}/factory.yaml", records.dump_yaml(definition)))
    return ok(top, "orchestrator", "change", "propose", "--factory", name, "--from", req)


def lead_of(top, role):
    return next((a for a in records.load_agents(top) if a["role"] == role), None)


def test_a_second_factory_validates_with_its_own_lead_and_starts_it(one_factory):
    top = one_factory
    out = propose(top, second())
    code, got = validate(top, out["id"])
    assert code == 0, got
    approve(top, out["id"], out["hash"])
    waits = []
    for _ in range(10):  # up to the agents step, which waits for this factory's own lead
        waiting = ok(top, "orchestrator", "change", "apply", out["id"])["waiting_on"]
        waits.append(waiting["step"])
        if waiting["step"] == "agents":
            break
        ok(top, "orchestrator", "change", "apply", out["id"], "--did", waiting["step"])
    assert waiting["left"] == ["web-lead"], waits
    before = lead_of(top, "dev-lead")
    drive(top, out["id"], factory="web")
    assert lead_of(top, "web-lead")["factory"] == "web" and lead_of(top, "dev-lead") == before
    assert ok(top, "orchestrator", "config", "validate", "--all")["findings"] == []


def test_a_second_factory_with_the_first_ones_lead_name_is_refused(one_factory):
    out = propose(one_factory, second(agents={}, areas=[{"name": "site", "lead": "dev-lead", "scope": {"web": ["**"]}}]))
    code, got = validate(one_factory, out["id"])
    assert code == 1 and any(f["rule"] == "roles" and "its own name" in f["message"] for f in got["findings"]), got


def test_the_types_lead_left_in_beside_a_new_one_says_how_to_leave_it_out(one_factory):
    out = propose(one_factory, second(agents={"web-lead": LEAD}))
    code, got = validate(one_factory, out["id"])
    assert code == 1 and any("set agents.dev-lead: null" in f["message"] for f in got["findings"]), got


def test_two_primaries_or_none_for_a_kind_are_refused(one_factory):
    definition = second()
    del definition["intake"]  # the type's own list: two primaries for one kind, none for the other
    out = propose(one_factory, definition)
    code, got = validate(one_factory, out["id"])
    assert code == 1 and [f["rule"] for f in got["findings"]] == ["primary", "primary"], got


@pytest.mark.parametrize("agents", [{"dev-lead": None, "web-lead": LEAD, "nobody": None},
                                    {"dev-lead": None, "web-lead": {**LEAD, "role_file": None}}])
def test_a_null_that_leaves_out_nothing_is_still_a_finding(one_factory, agents):
    out = propose(one_factory, second(agents=agents))
    code, got = validate(one_factory, out["id"])
    assert code == 1 and any(f["rule"] == "schema" for f in got["findings"]), got


def test_the_agents_step_never_takes_another_factorys_agent_for_its_lead(one_factory):
    """An agent the validator can't see, such as a running worker, holds the name: stopped before any write."""
    ok(one_factory, "orchestrator", "agents", "set", "web-lead", "--thread", "cmsg_01ExampleWorker", "--model", "opus",
       "--factory", "api", "--kind", "worker")
    out = propose(one_factory, second())
    assert validate(one_factory, out["id"])[0] == 0
    approve(one_factory, out["id"], out["hash"])
    code, got = ns_run(one_factory, "orchestrator", "change", "apply", out["id"])
    assert code == 3 and "agent of factory api" in got["error"]["message"]
    assert not (one_factory / "factories" / "web" / "factory.yaml").exists()
    assert lead_of(one_factory, "web-lead")["kind"] == "worker"


def test_factory_new_tells_the_orchestrator_both_settings():
    text = (SKILL / "commands" / "factory.md").read_text()
    part = text[text.index("## /factory new <type>"):text.index("## /factory <name> update type")]
    assert "Two factories never share a lead role" in part and "set the type's lead to `null`" in part
    assert "`primary: true` on each kind" in part and "exactly one factory is `primary`" in part
