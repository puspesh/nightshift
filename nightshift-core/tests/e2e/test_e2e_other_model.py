"""S9 end to end: asking another model from the packaged skill (plan other-model v1, checks 6 and 7).

From the unpacked zip, on a project set up with ``/factory init`` and ``/factory new development``
(test_scenario.py), the owner grants an ``other_model`` tool to the dev lead through the change path.
The adapter is a fake one installed next to the packaged adapters: it answers from a file and
remembers what it was sent, so nothing reaches the network. The lead asks once without an approval
(refused at the intent, nothing sent), once with the owner's approval of the prompt's hash (intent,
done event and one ``other_model_calls`` entry whose ``sent`` is the prompt byte for byte), once with
a secret in the prompt (refused), and a worker asks (refused).

Two reading checks follow (check 6): the vendor name appears only inside the adapter folder, and the
secrets scan passes on the plan's files.
"""

from __future__ import annotations

import json
import re
import shutil

import pytest

from e2e_support import CORE, Project, block, build_and_unpack, fm
from test_scenario import FACTORY, LEAD, init, new_factory

TOOL = "second_opinion"
PROMPT = "Review this diff for missed edge cases.\n\n```\n+ total = sum(rows)\n```\nAnswer in one list.\n"
GRANTED = FACTORY + f"""  {TOOL}:
    role: other_model
    adapter: fakemodel
agents:
  dev-lead:
    kind: lead
    role_file: roles/dev-lead.md
    lifetime: persistent
    standing: true
    tools: [code, tasks, {TOOL}]
"""
FAKE = '''"""A made-up other_model adapter for the end-to-end test: no network."""
import json, os, pathlib
STATE = pathlib.Path(os.environ["FAKE_MODEL_STATE"])

def request(prompt, options=None):
    calls = json.loads(STATE.read_text()) if STATE.is_file() else []
    calls.append(prompt)
    STATE.write_text(json.dumps(calls))
    return {"answer": "1. rows may be empty", "request_id": "req-example-1", "status": 200}
'''


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    skill = build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]
    folder = skill / "adapters" / "other_model"
    assert (folder / "openai" / "adapter.yaml").is_file()  # the real adapter ships in the package
    fake = folder / "fakemodel"
    fake.mkdir()
    (fake / "adapter.py").write_text(FAKE)
    shutil.copy(folder / "openai" / "adapter.yaml", fake / "adapter.yaml")
    return skill


@pytest.fixture
def granted(tmp_path, skill):
    p = Project(tmp_path, skill)
    p.env["FAKE_MODEL_STATE"] = str(tmp_path / "model-calls.json")
    init(p)
    new_factory(p)
    # The owner grants the tool to the lead: a loosening, so it waits for the owner's card.
    change = p.ok("orchestrator", "change", "propose", "--factory", "dev", body=fm(
        {"command": f"/factory dev grant {TOOL} to dev-lead", "short": "Grant a second opinion"},
        block("factories/dev/factory.yaml", GRANTED)))
    assert change["class"] == "loosen"
    p.validate(change["id"])
    code, err = p.run("orchestrator", "change", "apply", change["id"])
    assert code == 3 and "approval" in err["error"]["message"]
    p.approve_change(change, factory="dev")
    p.drive(change["id"], {})
    return p


def sent(p: Project) -> list[str]:
    f = p.tmp / "model-calls.json"
    return json.loads(f.read_text()) if f.is_file() else []


def ask(p: Project, role: str, prompt: str, run: str, *extra):
    f = p.body(prompt)
    f.write_bytes(prompt.encode("utf-8"))
    return p.run(role, "ask-model", "--tool", TOOL, "--prompt-file", f, "--run", run, "--lead-number", "1", *extra)


def open_run(p: Project) -> str:
    policy = p.ok("orchestrator", "policy", "render", "--factory", "dev")["policy_hash"]
    return p.ok(LEAD, "record", "write", "run-record", "--factory", "dev", "--lead-number", "1", body=fm({
        "factory": "dev", "policy_hash": policy, "trigger": "message:cmsg_01OwnerAsks", "timeline": [],
        "decisions": [], "ledger_events": [], "lessons": [], "result": None}))["id"]


def run_record(p: Project, run: str) -> dict:
    return p.ok(LEAD, "record", "show", run)["fields"]


def shown(p: Project, kind: str, **match) -> list[dict]:
    """The full fields of each ledger event of KIND whose fields hold MATCH."""
    rows = [p.ok("orchestrator", "record", "show", e["id"])["fields"] for e in p.events(kind)]
    return [r for r in rows if all(r.get(k) == v for k, v in match.items())]


def test_a_granted_lead_asks_with_the_owners_approval_and_everyone_else_is_refused(granted):
    p = granted
    run = open_run(p)
    prompt_hash = p.ok("orchestrator", "hash", str(p.body(PROMPT)))["hash"]

    # No approval and no auto action: refused at the intent, nothing sent, nothing logged.
    code, out = ask(p, LEAD, PROMPT, run)
    assert code == 3 and "auto action" in out["error"]["message"], out
    assert sent(p) == [] and not shown(p, "intent", effect_type="other_model_request")

    # The owner approves the prompt's hash; the lead asks under that approval.
    rid = p.request(LEAD, {"kind": "approval", "short": "Ask for a second opinion", "for": "effect",
                           "what": "Send one review question to another model", "hash": prompt_hash,
                           "effect_type": "other_model_request", "evidence": [f"run:{run}"],
                           "undo": "none needed: the answer is data", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    p.ask_owner(rid, prompt_hash)
    approval = p.owner_approves(rid, "effect", prompt_hash, factory="dev")
    code, out = ask(p, LEAD, PROMPT, run, "--approval", approval)
    assert code == 0, out
    assert out["answer"] == "1. rows may be empty" and out["adapter"] == "fakemodel" and out["run"] == run
    assert sent(p) == [PROMPT]

    [intent] = shown(p, "intent", effect_type="other_model_request")
    assert intent["id"] == out["effect"] and intent["approval"] == approval and intent["hash"] == prompt_hash
    [done] = shown(p, "done", effect_id=intent["id"])
    assert done["id"] == out["event"] and done["evidence"]
    [entry] = run_record(p, run)["other_model_calls"]
    assert entry["sent"].encode("utf-8") == PROMPT.encode("utf-8")  # byte for byte
    assert (entry["tool"], entry["adapter"], entry["result"], entry["effect"]) == \
        (TOOL, "fakemodel", "1. rows may be empty", intent["id"])

    # A prompt with a secret in it is refused before anything is sent.
    secretish = "api_token = " + "Ab1" * 6  # built at run time, so no secret-shaped string sits in this file
    code, out = ask(p, LEAD, PROMPT + secretish + "\n", run)
    assert code == 3 and "secret" in out["error"]["message"], out

    # A worker never asks, even under the lead's run.
    code, out = ask(p, "coder-1", PROMPT, run)
    assert code == 3 and "only a lead" in out["error"]["message"], out
    assert sent(p) == [PROMPT] and len(run_record(p, run)["other_model_calls"]) == 1


VENDOR = re.compile(r"openai", re.I)


def test_the_vendor_name_stays_inside_its_adapter_folder_and_the_scan_passes(tmp_path, skill):
    """Check 6: the provider's name appears in none of the plan's files outside its adapter folder (the
    CHANGELOG included, which names only adapters/other_model/); the secrets scan finds nothing in them."""
    files = [CORE / "skill/nightshift-core/scripts/nslib/other_model.py",
             CORE / "registry/effects/other_model_request.yaml",
             CORE / "skill/nightshift-core/roles/lead.md", CORE / "skill/nightshift-core/actions.md",
             CORE / "docs/cli.md", CORE / "docs/adapters.md", CORE / "tests/e2e/test_e2e_other_model.py"]
    for f in files[:-1] + [CORE / "skill/nightshift-core/CHANGELOG.md"]:
        assert not VENDOR.search(f.read_text()), f
    p = Project(tmp_path, skill)
    out = p.ok("steward", "secrets", "scan", *files, CORE / "adapters/other_model/openai/adapter.py")
    assert out["findings"] == []
