"""S1 T3: a freeze holds effects (plan announcements v2, acceptance check 5; decision D6).

An active announcement whose `holds` names an effect type refuses `effect intent` for that type,
with exit 3 and error code `frozen`, for the intents its audience covers. Nothing is recorded.
"""

import json
from datetime import timedelta

import pytest

import ns
from effects_support import HASH_A, NOW, Ctx, effects, fake_adapter, ledger, project  # noqa: F401
from nslib import Refused, announce

KEY = "pr=42,head_commit=9f8e7d6,repo=app"
LATER = NOW + timedelta(hours=2)


@pytest.fixture
def frozen_project(project):
    (project.root / "status").mkdir(exist_ok=True)
    agents = [{"role": r, "kind": k, "factory": f, "thread": t, "model": "opus", "standing": k == "lead",
               "state": "running", "last_seen": "2026-12-30T09:00:00Z", **({"lead_number": 1} if k == "lead" else {})}
              for r, k, f, t in [("orchestrator", "orchestrator", None, "coordinator"),
                                 ("dev-lead", "lead", "dev", "cmsg_01ExampleLead"),
                                 ("other-lead", "lead", "dev", "cmsg_01ExampleOther")]]
    (project.root / "status" / "agents.json").write_text(json.dumps({"agents": agents}))
    return project


def freeze(project, holds=("merge_code_pr",), audience="factory:dev", expires=NOW + timedelta(hours=1)):
    out = announce.send(Ctx(project.root, "orchestrator"), audience=audience, text="Merges are frozen.",
                        why="A rollback is being checked.", urgency="urgent",
                        expires=expires.strftime("%Y-%m-%dT%H:%M:%SZ"), holds=list(holds))
    return out["id"]


def intent(project, approval, key=KEY, role="dev-lead", now=NOW):
    return effects.cli(["intent", "merge_code_pr", "--factory", "dev", "--key", key,
                        "--content-hash", HASH_A, "--approval", approval], Ctx(project.root, role, now))


def intents(project):
    return ledger.events(project.root, kind="intent")


@pytest.mark.parametrize("key", [KEY, KEY + ",incident=x", KEY + ",incident=x,rollback=yes"])
def test_a_freeze_refuses_the_intent_whatever_the_key(frozen_project, fake_adapter, key):
    aid = freeze(frozen_project)
    with pytest.raises(Refused) as exc:
        intent(frozen_project, frozen_project.approval(), key=key)
    err = exc.value
    assert err.code == 3 and err.name == "frozen"
    assert aid in str(err) and "2026-12-30T11:00:00Z" in str(err)
    assert err.result == {"announcement": aid, "expires_at": "2026-12-30T11:00:00Z"}
    assert intents(frozen_project) == []


def test_ns_reports_frozen_with_exit_3(frozen_project, fake_adapter, capsys):
    aid = freeze(frozen_project)
    approval = frozen_project.approval()
    code = ns.main(["--root", str(frozen_project.root), "--now", "2026-12-30T10:00:00Z", "--role", "dev-lead",
                    "effect", "intent", "merge_code_pr", "--factory", "dev", "--key", KEY + ",incident=x",
                    "--content-hash", HASH_A, "--approval", approval])
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out["error"]["code"] == "frozen" and out["announcement"] == aid
    assert intents(frozen_project) == []


def test_the_intent_passes_after_announce_end(frozen_project, fake_adapter):
    aid = freeze(frozen_project)
    approval = frozen_project.approval()
    with pytest.raises(Refused):
        intent(frozen_project, approval)
    announce.end(Ctx(frozen_project.root, "orchestrator"), aid, "message:owner-msg-1")
    assert intent(frozen_project, approval)["intent"]


def test_the_intent_passes_after_expiry(frozen_project, fake_adapter):
    freeze(frozen_project)
    assert intent(frozen_project, frozen_project.approval(), now=LATER)["intent"]


def test_a_type_the_freeze_does_not_name_passes(frozen_project, fake_adapter):
    freeze(frozen_project, holds=("publish_post",))
    assert intent(frozen_project, frozen_project.approval())["intent"]


@pytest.mark.parametrize("audience", ["all", "factory:dev"])
def test_all_and_factory_audiences_hold_the_factory(frozen_project, fake_adapter, audience):
    freeze(frozen_project, audience=audience)
    with pytest.raises(Refused):
        intent(frozen_project, frozen_project.approval())


def test_a_role_audience_holds_only_that_roles_intents(frozen_project, fake_adapter):
    freeze(frozen_project, audience="role:other-lead")
    assert intent(frozen_project, frozen_project.approval())["intent"]  # dev-lead is not held
    with pytest.raises(Refused) as exc:
        intent(frozen_project, frozen_project.approval(), key="pr=43,head_commit=9f8e7d6,repo=app",
               role="other-lead")
    assert exc.value.name == "frozen"


def test_freeze_holding_reads_only_type_factory_and_role(frozen_project):
    aid = freeze(frozen_project)
    hold = lambda t, f, r: effects.freeze_holding(frozen_project.root, NOW, t, f, r)  # noqa: E731
    assert hold("merge_code_pr", "dev", "dev-lead")["id"] == aid
    assert hold("merge_code_pr", "other", "dev-lead") is None
    assert hold("env_var_change", "dev", "dev-lead") is None
