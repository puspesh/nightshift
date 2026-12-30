"""S1 end to end: announcements and freezes from the packaged skill (plan announcements v2, checks 6, 8, 9).

From the unpacked zip, on a project set up with ``/factory init`` and ``/factory new development``
(test_scenario.py), the orchestrator sends an urgent freeze on merges. The lead sees and acks it, a
coder that doesn't ack is resent and then flagged, the waiting merge approval is marked as held, the
merge intent is refused as frozen, and once the freeze ends the same intent passes.

Two reading checks follow: each announcement rule is written once, in actions.md, and the role files
cite it (check 6); the new code, schemas and rules name no vendor, and the secrets scan passes (check 8).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from e2e_support import ADDRESS, BASE, CORE, Project, build_and_unpack, fake_gh
from test_scenario import LEAD, code, hash_of, init, new_factory, open_branch_pr

SKILL = CORE / "skill" / "nightshift-core"
CODER = "coder-1"


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    new_factory(p)
    p.ok("orchestrator", "agents", "set", CODER, "--thread", "cmsg_01Examplecoder1", "--model", "opus",
         "--factory", "dev", "--kind", "worker")
    return p


def later(p: Project, minutes: int) -> None:
    p.clock += minutes * 60


def ids(listing: dict) -> dict:
    return {a["id"]: a for a in listing["announcements"]}


def test_an_urgent_freeze_from_send_to_end(running):
    p = running

    # A pull request waits for the owner's merge approval.
    pr = open_branch_pr(p, CODER, "task/example-t1", "T1: example", "T1 work")
    head = pr["head_sha"]
    content = hash_of(p, head)
    rid = p.request(LEAD, {"kind": "approval", "short": f"Merge PR {pr['number']}", "for": "merge",
                           "what": f"Merge PR {pr['number']} at {head}", "hash": content,
                           "effect_type": "merge_code_pr", "evidence": [f"pr:{pr['number']}", pr["url"]],
                           "undo": "a revert PR", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    p.ask_owner(rid, content)

    # The orchestrator sends an urgent freeze on merges for the factory.
    sent = p.ok("orchestrator", "announce", "send", "--audience", "factory:dev", "--urgency", "urgent",
                "--text", "No merges into the base branch until the check is done.",
                "--why", "A made-up incident is being checked.", "--expires", "2026-12-31T10:00:00Z",
                "--holds", "merge_code_pr")
    aid = sent["id"]
    assert {t["role"] for t in sent["threads"]} == {LEAD, CODER}

    # The waiting approval is marked as held.
    p.ok("orchestrator", "status", "rebuild")
    (item,) = [i for i in p.json("status/waiting.json")["items"] if i["request"] == rid]
    assert item["held_by_freeze"] is True

    # The lead sees it at the start of its run and acks it; a second ack changes nothing.
    seen = ids(p.ok(LEAD, "announce", "list"))[aid]
    assert seen["holds"] == ["merge_code_pr"] and seen["acked"] is False
    first = p.ok(LEAD, "announce", "ack", aid)
    assert first["written"] and first["path"].endswith("/acks/cmsg_01Exampledevlead.md")
    assert p.ok(LEAD, "announce", "ack", aid)["written"] is False
    seen = ids(p.ok(LEAD, "announce", "list"))[aid]
    assert (seen["acked"], seen["acks"]) == (True, 1)

    # The coder doesn't ack: 15 minutes on it is resent, 15 minutes after the resend it is flagged.
    later(p, 15)
    due = p.ok("orchestrator", "announce", "due")
    assert [(d["announcement"], d["role"]) for d in due["resend"]] == [(aid, CODER)] and due["flags"] == []
    p.ok("orchestrator", "announce", "resent", aid)
    later(p, 15)
    due = p.ok("orchestrator", "announce", "due")
    assert due["resend"] == [] and [(d["announcement"], d["role"]) for d in due["flags"]] == [(aid, CODER)]
    code_, report = p.run("steward", "steward", "check", "--only", "announcements")
    assert code_ == 1 and any(aid in str(f) for f in report["flags"]), report

    # The owner approves the merge, and the lead's intent is held by the freeze, whatever its key holds.
    approval = p.owner_approves(rid, "merge", content, factory="dev")
    key = f"repo={ADDRESS},pr={pr['number']},head_commit={head}"
    for extra in ("", ",incident=x"):
        code_, out = p.run(LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev", "--key", key + extra,
                           "--content-hash", content, "--approval", approval)
        assert code_ == 3 and out["error"]["code"] == "frozen", out
        assert out["announcement"] == aid and out["expires_at"] == "2026-12-31T10:00:00Z"
    assert p.events("intent") == []

    # The orchestrator ends it early, citing the owner's message; nothing is due; the intent passes.
    p.ok("orchestrator", "announce", "end", aid, "--source", "message:cmsg_01OwnerLifts")
    assert ids(p.ok(LEAD, "announce", "list")) == {}
    assert ids(p.ok(LEAD, "announce", "list", "--all"))[aid]["state"] == "ended"
    due = p.ok("orchestrator", "announce", "due")
    assert (due["resend"], due["flags"]) == ([], [])
    intent = p.ok(LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev", "--key", key,
                  "--content-hash", content, "--approval", approval)["intent"]
    merged = code(p, LEAD, "merge", "--repo", ADDRESS, "--pr", pr["number"], "--expected-head", head,
                  "--intent", intent)
    assert p.gh()["repos"][ADDRESS]["prs"][str(pr["number"])]["base"] == BASE and merged["merge_sha"]

    # The ledger holds send, resend and end, each citing the announcement.
    # (`ledger list` leaves out action and announcement, so each event is read with `record show`.)
    shown = [p.ok("orchestrator", "record", "show", e["id"])["fields"] for e in p.events("announcement")]
    actions = [(f["action"], f["announcement"]) for f in shown]
    assert actions == [("sent", aid), ("resent", aid), ("ended", aid)]
    paths = [str(x) for x in (p.root / "announcements").rglob("*.md")]
    assert len(paths) == 2  # the record and the lead's one ack
    assert p.ok("orchestrator", "record", "check", *[str(x) for x in (p.root / "ledger").rglob("*.md")])[
        "findings"] == []


# --------------------------------------------------------------------------
# Check 6: each rule written once, in actions.md; the role files cite it.

ROLE_FILES = ("lead", "worker", "reviewer", "steward", "orchestrator")


def section(text: str, heading: str) -> str:
    m = re.search(rf"^### {heading}\n(.*?)(?=^##)", text, re.S | re.M)
    assert m, heading
    return m[1]


def test_actions_md_holds_each_announcement_rule():
    rules = section((SKILL / "actions.md").read_text(), "announce")
    for word in ("**Sending.**", "**Reading.**", "**Resending and flagging.**", "**Subagents.**",
                 "announce send", "announce list", "announce ack", "announce due", "announce resent",
                 "announce end"):
        assert word in rules, word


@pytest.mark.parametrize("role", ROLE_FILES)
def test_role_files_cite_actions_md_and_do_not_repeat_it(role):
    text = (SKILL / "roles" / f"{role}.md").read_text()
    lines = [ln for ln in text.splitlines() if "announce" in ln.lower()]
    assert lines, role
    assert any('actions.md, "announce"' in ln for ln in lines), role
    # The resend timing and the subagent rule's details live only in actions.md.
    assert "15 minutes" not in text and "drops any part of the result" not in text


def test_nothing_says_announcements_are_not_enabled():
    for path in [SKILL / "actions.md", SKILL / "SKILL.md", *sorted((SKILL / "roles").glob("*.md")),
                 *sorted((SKILL / "templates").rglob("*.md")), CORE / "docs" / "cli.md", CORE / "docs" / "formats.md"]:
        for line in path.read_text().splitlines():
            if "announce" in line.lower():
                assert "not enabled" not in line.lower() and "exit 9" not in line.lower(), (path.name, line)


# --------------------------------------------------------------------------
# Check 8: generic, and nothing secret-shaped

VENDORS = re.compile(r"github|vercel|beads|linear|openai|slack|notion|claude", re.I)
NEW_FILES = [
    SKILL / "scripts" / "nslib" / "announce.py",
    CORE / "schemas" / "records" / "announcement.json",
    CORE / "schemas" / "records" / "ack.json",
    SKILL / "templates" / "records" / "announcement.md",
    SKILL / "templates" / "records" / "ack.md",
]


@pytest.mark.parametrize("path", NEW_FILES, ids=lambda x: x.name)
def test_new_files_name_no_vendor(path):
    assert not VENDORS.search(path.read_text()), path


def test_announcement_rules_and_freeze_code_name_no_vendor():
    assert not VENDORS.search(section((SKILL / "actions.md").read_text(), "announce"))
    effects = (SKILL / "scripts" / "nslib" / "effects.py").read_text()
    freeze = effects[effects.index("class Frozen"):effects.index("# Small helpers")]
    assert not VENDORS.search(freeze)


def test_secrets_scan_passes_on_the_s1_files(running):
    files = NEW_FILES + [SKILL / "actions.md", SKILL / "scripts" / "nslib" / "effects.py",
                         SKILL / "scripts" / "nslib" / "status.py", SKILL / "scripts" / "nslib" / "steward.py",
                         Path(__file__)]
    assert running.ok("orchestrator", "secrets", "scan", *files)["findings"] == []
