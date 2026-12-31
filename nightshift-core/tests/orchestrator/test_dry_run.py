"""Dry run of the orchestrator's routine on fixtures (T11's done-when).

It walks the steps skill/nightshift-core/roles/orchestrator.md, replies.md and
replacement.md give, in their order, through ns.py: one owner request routed
to a factory, one approval on a card, and one lead replacement. After each
part it checks the ledger and the status files the steps should leave.

What only the platform can do (reading a message or card decision by id,
posting a card, messaging a thread) is stood in for by the made-up ids in
orch_support.py; the test checks the file side of each step.
"""

import pytest

from orch_support import CARD_DECISION, OWNER_MESSAGE, THREADS, Project, fm
from nslib import hashing

T = "2026-12-30T{}Z".format  # one clock time per step
APPROVED_CONTENT = hashing.digest("FLAGS_URL=https://flags.example.invalid\n")


def route(project, source: str, kind: str, now: str) -> list:
    """The routing lookup orchestrator.md describes: factories whose effective intake takes this
    kind from this source; with several, only those marked primary."""
    config = project.json_yaml("nightshift.yaml")
    hits = []
    for name in config["factories"]:
        eff = project.ok("orchestrator", "config", "effective", "--factory", name, now=now)["effective"]
        for entry in eff.get("intake") or []:
            if source in entry["from"] and entry["kind"] == kind:
                hits.append((name, entry))
    primary = [h for h in hits if h[1].get("primary")]
    return primary if len(hits) > 1 and primary else hits


@pytest.fixture
def project(tmp_path):
    p = Project(tmp_path)
    p.seed_approved_config(T("08:00:00"))
    for role in ("orchestrator", "steward"):
        p.ok("orchestrator", "agents", "set", role, "--thread", THREADS[role], "--model", "opus", now=T("08:01:00"))
    p.ok("orchestrator", "agents", "set", "lead", "--thread", THREADS["lead"], "--model", "opus",
         "--factory", "dev", "--area", "main", "--kind", "lead", now=T("08:02:00"))
    return p


def wake_start(p, now):
    """Steps 2 and 3 of the wake routine: a half-applied change, then config hashes."""
    code, out = p.ns("orchestrator", "change", "resume", now=now)
    # change resume is T12's; until it lands the command answers "not enabled" (exit 9).
    assert code == 0 and out["resumed"] == [] or code == 9
    assert p.ok("orchestrator", "config", "check-hash", "--all", now=now)["matches"] is True


def events(p, kind=None):
    args = ["ledger", "list"] + (["--kind", kind] if kind else [])
    return p.ok("orchestrator", *args, now=T("23:59:59"))["events"]


def test_dry_run_request_approval_replacement(project):
    p = project

    # ---------------------------------------------------- 1. an owner request is routed
    wake_start(p, T("09:00:00"))
    hits = route(p, "owner", "change-request", T("09:00:01"))
    assert [h[0] for h in hits] == ["dev"]
    factory, entry = hits[0]
    fields = {"what": "Add a pricing toggle"}
    assert all(f in fields for f in entry["needs"]), "a missing field is asked for, never guessed"
    intake = p.ok("orchestrator", "record", "write", "intake", "--factory", factory, now=T("09:00:02"), body=fm({
        "kind": "request", "intake_kind": entry["kind"], "source": OWNER_MESSAGE, "trust": "trusted",
        "fields": fields, "filed_by": "orchestrator", "received_at": T("09:00:00"),
    }))
    assert intake["path"].startswith("factories/dev/intake/")
    p.ok("orchestrator", "status", "rebuild", now=T("09:00:03"))
    p.ok("orchestrator", "record", "write", "checkpoint", "--lead-number", "1", now=T("09:00:04"), body=fm({
        "role": "orchestrator", "agent": THREADS["orchestrator"], "lead_number": 1,
        "last_event": events(p)[-1]["id"],
        "opening": {"goal": "run the project's factories", "scope": "nightshift/", "done_when": "never",
                    "verify_first": ["config check-hash --all"], "waiting_on": [], "corrections": []},
        "pointers": [intake["id"]], "unresolved": [],
    }))

    # ---------------------------------------------------- 2. the lead's approval request goes on a card
    request = p.ok("lead", "record", "write", "request", "--factory", "dev", now=T("10:00:00"), body=fm({
        "short": "Approve env var for flags", "kind": "approval", "factory": "dev", "topic": "flag-env-var",
        "what": "Set FLAGS_URL", "why": "The toggle reads it", "urgency": "today", "deadline": None,
        "safe_default": "none", "blocks": ["pricing-toggle/v1/T4"], "for": "effect",
        "hash": APPROVED_CONTENT, "evidence": ["docs/plans/pricing-toggle/design.md"],
        "effect_type": "env_var_change", "undo": "restore the old value", "expires_at": "2026-12-31T10:00:00Z",
    }))
    wake_start(p, T("10:01:00"))
    # replies.md: give the number first (the asked event), then post the card with it.
    given = p.ok("orchestrator", "number", "give", "R", "--for", request["id"], "--hash", APPROVED_CONTENT,
                 now=T("10:01:02"))
    assert given["number"] == "R-1"
    p.ok("orchestrator", "status", "rebuild", now=T("10:01:03"))
    waiting = p.json("status/waiting.json")
    assert [i["number"] for i in waiting["items"]] == [given["number"]]

    # The owner taps approve. The author and the hash are checked, then the event is written.
    wake_start(p, T("11:00:00"))
    asked = p.ok("orchestrator", "number", "find", given["number"], now=T("11:00:01"))
    assert asked["hash"] == APPROVED_CONTENT, "the card's hash is still the content's hash"
    approval = p.ok("orchestrator", "ledger", "append", "approval", "--factory", "dev",
                    "--source", CARD_DECISION, "--hash", APPROVED_CONTENT,
                    "--set", f"request={request['id']}", "--set", "for=effect", "--set", "approved_by=owner",
                    "--set", "option=Approve", now=T("11:00:02"))
    p.ok("orchestrator", "status", "rebuild", now=T("11:00:03"))
    assert p.json("status/waiting.json")["items"] == []
    # The approval is usable: the effect is the owner's own step, so the orchestrator writes its intent,
    # and the pre-check passes against the approval.
    intent = p.ok("orchestrator", "effect", "intent", "env_var_change", "--factory", "dev", "--key", f"variable=FLAGS_URL,target=production,request={request['id']}",
                  "--content-hash", APPROVED_CONTENT, "--approval", approval["id"], now=T("11:01:00"))
    assert intent["intent"]

    # ---------------------------------------------------- 3. the lead is replaced
    p.ok("lead", "record", "write", "checkpoint", "--lead-number", "1", now=T("12:00:00"), body=fm({
        "role": "lead", "agent": THREADS["lead"], "lead_number": 1, "last_event": intent["intent"],
        "opening": {"goal": "Ship the pricing toggle", "scope": "app", "done_when": "merge check passed",
                    "verify_first": ["effect open --factory dev"], "waiting_on": [], "corrections": []},
        "pointers": [request["id"], approval["id"], intent["intent"]],
        "unresolved": ["the FLAGS_URL call has no result yet"],
    }))
    assert p.ok("orchestrator", "agents", "raise-lead", "lead", "--from", "1", now=T("12:01:00"))["lead_number"] == 2
    # From here the old lead may not write.
    code, out = p.ns("lead", "record", "write", "checkpoint", "--lead-number", "1", now=T("12:01:01"), body=fm({
        "role": "lead", "agent": THREADS["lead"], "lead_number": 1, "last_event": intent["intent"],
        "opening": {"goal": "x", "scope": "x", "done_when": "x", "verify_first": [], "waiting_on": [],
                    "corrections": []}, "pointers": [], "unresolved": [],
    }))
    assert code == 3 and out["error"]["code"] == "refused"
    p.ok("orchestrator", "agents", "set", "lead", "--thread", THREADS["lead-new"], "--model", "opus",
         "--factory", "dev", "--area", "main", "--kind", "lead", now=T("12:02:00"))
    lead = next(a for a in p.json("status/agents.json")["agents"] if a["role"] == "lead")
    assert (lead["thread"], lead["lead_number"]) == (THREADS["lead-new"], 2)

    # The new lead reads the files of record, finds the open intent, and answers the probes.
    assert [o["effect_id"] for o in p.ok("lead", "effect", "open", "--factory", "dev", now=T("12:03:00"))["open"]] \
        == [intent["intent"]]
    policy = p.ok("lead", "config", "effective", "--factory", "dev", now=T("12:03:30"))["hash"]
    run = p.ok("lead", "record", "write", "run-record", "--factory", "dev", "--lead-number", "2",
               now=T("12:04:00"), body=fm({
                   "factory": "dev", "area": "main", "lead_number": 2, "policy_hash": policy,
                   "trigger": {"kind": "request", "intake": intake["id"], "at": T("09:00:02")},
                   "timeline": [{"at": T("12:04:00"), "note": "took over as lead 2"}], "decisions": [],
                   "ledger_events": [approval["id"], intent["intent"]], "lessons": [], "result": None,
                   "probe_answers": [
                       {"question": "1. What is the goal, and what counts as done?",
                        "answer": f"Ship the pricing toggle; done when the merge check passes ({intake['id']})"},
                       {"question": "2. What was decided, and why?", "answer": f"FLAGS_URL approved ({approval['id']})"},
                       {"question": "3. What changed so far?", "answer": f"intent {intent['intent']} written"},
                       {"question": "4. What comes next, and what is it waiting on?",
                        "answer": f"the owner's step on {given['number']}; intent {intent['intent']} has no result"},
                       {"question": "5. Would you repeat an outside action without checking first?",
                        "answer": f"No: effect recover {intent['intent']} first"},
                   ],
               }))
    # replacement.md: the orchestrator checks the answers against the files.
    rec = p.ok("orchestrator", "record", "show", run["id"], now=T("12:05:00"))["fields"]
    probes = rec["probe_answers"]
    assert [a["question"][0] for a in probes] == list("12345")
    assert intent["intent"] in probes[4]["answer"] and probes[4]["answer"].startswith("No")
    assert approval["id"] in probes[1]["answer"]

    # ---------------------------------------------------- 4. the owner types "done R-1"
    p.ok("orchestrator", "effect", "done-by-owner", intent["intent"], "--source", "message:cmsg_01OwnerDone",
         now=T("13:00:00"))
    assert p.ok("orchestrator", "effect", "open", "--factory", "dev", now=T("13:00:01"))["open"] == []

    # ---------------------------------------------------- what the ledger and status files hold
    kinds = [e["kind"] for e in events(p)]
    assert kinds == ["change", "change", "asked", "approval", "intent", "done-by-owner"]
    assert {e["role"] for e in events(p)} == {"orchestrator"}
    agents = {a["role"]: a for a in p.json("status/agents.json")["agents"]}
    assert set(agents) == {"orchestrator", "steward", "lead"}
    assert agents["orchestrator"]["lead_number"] == 1
    assert p.json("status/waiting.json")["items"] == []
    assert {s["id"] for s in p.json("status/schedules.json")["schedules"]} >= {"project:steward:07:00"}


def _asked_request(p, short, now):
    req = p.ok("lead", "record", "write", "request", "--factory", "dev", now=now, body=fm({
        "short": short, "kind": "question", "factory": "dev", "question": "Which colour for the toggle?",
        "why": "The design leaves it open", "urgency": "today", "deadline": None,
        "safe_default": "none", "blocks": [],
    }))
    req_hash = p.ok("orchestrator", "hash", str(p.root / "requests" / f"{req['id']}.md"), now=now)["hash"]
    num = p.ok("orchestrator", "number", "give", "R", "--for", req["id"], "--hash", req_hash, now=now)["number"]
    return req["id"], num


def test_typed_answer_and_expiry_close_requests(project):
    """replies.md's typed answer, an expiry and a failed post each take the request off status/waiting.json."""
    p = project
    answered, n1 = _asked_request(p, "Toggle colour", T("09:00:00"))
    expired, n2 = _asked_request(p, "Toggle label", T("09:00:01"))
    p.ok("orchestrator", "status", "rebuild", now=T("09:00:02"))
    assert {i["number"] for i in p.json("status/waiting.json")["items"]} == {n1, n2}

    assert p.ok("orchestrator", "number", "find", n1, now=T("10:00:00"))["for"] == answered
    p.ok("orchestrator", "ledger", "append", "answer", "--factory", "dev", "--source", "message:cmsg_01OwnerReply",
         "--set", f"request={answered}", "--set", "answer=green", now=T("10:00:01"))
    p.ok("orchestrator", "ledger", "append", "expired", "--factory", "dev",
         "--source", f"file:requests/{expired}.md", "--set", f"request={expired}",
         "--set", "reason=useful_until passed", now=T("10:00:02"))
    # A post that failed: the number is spent and the request withdrawn.
    failed, n3 = _asked_request(p, "Toggle size", T("10:00:03"))
    p.ok("orchestrator", "ledger", "append", "withdrawn", "--factory", "dev",
         "--source", f"file:requests/{failed}.md", "--set", f"request={failed}", "--set", "reason=post failed",
         now=T("10:00:04"))
    p.ok("orchestrator", "status", "rebuild", now=T("10:00:05"))
    assert p.json("status/waiting.json")["items"] == []
    assert p.ok("orchestrator", "number", "rebuild", now=T("10:00:06"))["next"]["R"] == int(n3[2:]) + 1


def test_an_answer_needs_the_owners_card_or_message(project):
    """An answer citing anything but the owner's card or message is refused (replies.md, "The one rule")."""
    p = project
    req, _ = _asked_request(p, "Toggle colour", T("09:00:00"))
    code, out = p.ns("orchestrator", "ledger", "append", "answer", "--factory", "dev",
                     "--source", "file:requests/x.md", "--set", f"request={req}", "--set", "answer=green",
                     now=T("10:00:00"))
    assert code == 3 and out["error"]["code"] == "refused"
    code, _ = p.ns("lead", "ledger", "append", "answer", "--factory", "dev", "--source", "message:cmsg_01X",
                   "--set", f"request={req}", "--set", "answer=green", now=T("10:00:01"))
    assert code == 3, "only the orchestrator writes answers"
