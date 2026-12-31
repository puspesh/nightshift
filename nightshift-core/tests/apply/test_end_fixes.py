"""core-follow-ups-2 T4: the ending fixes (acceptance check 4).

- A task an end marks ``close`` is closed through the task store's ``close`` operation: the files store
  and a made-up store.
- A second init can't be proposed while one waits (after a remove).
- /factory remove raises a setup to-do two factories share once.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apply_helpers import approve, drive, ok, run, todo_request, validate
from end_support import DEV_TASKS, build, propose_end, propose_remove
from nslib import adapters, records, setup_todos
from nslib import apply as apply_mod
from nslib.effective import read_change


def _end(root, tmp_path):
    code, out = propose_end(root, tmp_path)
    assert code == 0, out
    assert validate(root, out["id"])[0] == 0
    approve(root, out["id"], out["hash"], factory="dev")
    drive(root, out["id"], factory="dev")
    return out["id"]


def _archived_task(root, tid) -> dict:
    (folder,) = (root / "archive").glob("dev-*")
    return records.read(folder / "tasks" / f"{tid.replace('/', '__')}.md")[0]


# ---- closing tasks --------------------------------------------------------------------------------------


def test_files_store_closes_a_close_task_and_hands_the_other(tmp_path):
    root = build(tmp_path)
    cid = _end(root, tmp_path)
    closed = _archived_task(root, DEV_TASKS[1])  # T2 had no taker: closed through the store, then archived
    assert closed["stage"] == "done"
    assert closed["closed_reason"] == f"factory dev ended (change {cid})"
    assert closed["history"][-1]["actor"] == "orchestrator"
    assert closed["history"][-1]["change"] == f"closed: factory dev ended (change {cid})"
    assert _archived_task(root, DEV_TASKS[0])["stage"] != "done"  # T1 went to content's intake instead


def test_files_store_close_for_an_end_is_refused_without_that_change(tmp_path):
    root = build(tmp_path)
    code, out = propose_end(root, tmp_path)
    assert code == 0
    tid = DEV_TASKS[1]
    # Proposed but not applied: no ledger change event yet.
    code, err = run(root, "orchestrator", "tasks", "close", tid, "--factory", "dev", "--end-change", out["id"])
    assert code == 3 and "ledger" in err["error"]["message"]
    # A task the change doesn't mark close.
    code, err = run(root, "orchestrator", "tasks", "close", DEV_TASKS[0], "--factory", "dev",
                    "--end-change", out["id"])
    assert code == 3
    # Only the orchestrator.
    code, _ = run(root, "lead", "tasks", "close", tid, "--factory", "dev", "--end-change", out["id"])
    assert code == 3
    task = records.read(root / "factories" / "dev" / "tasks" / f"{tid.replace('/', '__')}.md")[0]
    assert task["stage"] != "done"


FAKE_STORE = '''
import json
from pathlib import Path

LOG = Path(__file__).with_name("calls.jsonl")


def cli(argv, ctx):
    with LOG.open("a") as f:
        f.write(json.dumps({"argv": argv, "role": ctx.role}) + "\\n")
    sub = argv[0]
    if sub == "list":
        factory = argv[argv.index("--factory") + 1] if "--factory" in argv else None
        tasks = [{"id": "made-up/v1/T9", "stage": "ready", "waits_on": []}] if factory == "dev" else []
        return {"tasks": tasks}
    if sub == "close":
        return {"id": argv[1]}
    return {}
'''


@pytest.fixture
def fake_store(tmp_path, monkeypatch):
    """A made-up task store adapter, installed: it logs every call."""
    folder = tmp_path / "adapters" / "task_store" / "made-up-store"
    folder.mkdir(parents=True)
    (folder / "adapter.py").write_text(FAKE_STORE)
    (folder / "adapter.yaml").write_text("adapter: made-up-store\nrole: task_store\n"
                                         "operations: [create, update, close, label, link, list, get]\nsetup: []\n")
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "adapters" / role, *real(role)])
    return folder / "calls.jsonl"


def test_any_task_store_gets_the_close_call(tmp_path, fake_store):
    root = build(tmp_path, link=False, depends=False)
    path = root / "nightshift.yaml"
    path.write_text(path.read_text().replace("task_store: files", "task_store: made-up-store"))
    code, out = propose_end(root, tmp_path)
    assert code == 0, out
    assert read_change(root, out["id"])[0]["end"]["tasks"] == [{"task": "made-up/v1/T9", "to": "close"}]
    assert validate(root, out["id"])[0] == 0
    approve(root, out["id"], out["hash"], factory="dev")
    drive(root, out["id"], factory="dev")
    calls = [json.loads(line) for line in fake_store.read_text().splitlines()]
    closes = [c for c in calls if c["argv"][0] == "close"]
    assert closes == [{"argv": ["close", "made-up/v1/T9", "--factory", "dev", "--end-change", out["id"],
                                "--reason", f"factory dev ended (change {out['id']})"], "role": "orchestrator"}]


# ---- a second init ----------------------------------------------------------------------------------------


def _removed(root, tmp_path):
    out = propose_remove(root, tmp_path)[1]
    validate(root, out["id"])
    approve(root, out["id"], out["hash"])
    drive(root, out["id"])
    assert apply_mod.removed(root) == out["id"]


def test_a_second_init_waits_for_the_first(tmp_path):
    root = build(tmp_path)
    _removed(root, tmp_path)
    again = tmp_path / "init-again.md"
    again.write_text((tmp_path / "init.md").read_text())
    first = ok(root, "orchestrator", "init", "--from", again)
    code, err = run(root, "orchestrator", "init", "--from", again)
    assert code == 3 and first["change"] in err["error"]["message"]
    req = tmp_path / "init-change.md"
    req.write_text("---\ncommand: /factory init\nshort: Set up again\n---\n")
    code, err = run(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert code == 3 and first["change"] in err["error"]["message"]
    # Once the first is applied, init is refused as usual (set up again), never as waiting.
    validate(root, first["change"])
    approve(root, first["change"], first["hash"])
    drive(root, first["change"])
    assert apply_mod.waiting_init(root) is None
    code, err = run(root, "orchestrator", "init", "--from", again)
    assert code == 3 and "waiting" not in err["error"]["message"]


# ---- remove's to-dos --------------------------------------------------------------------------------------


@pytest.fixture
def shared_step(tmp_path, monkeypatch):
    """A made-up host adapter with one setup step, used by both factories."""
    folder = tmp_path / "adapters" / "code_host" / "example-host"
    folder.mkdir(parents=True)
    (folder / "adapter.py").write_text("def cli(argv, ctx):\n    return {}\n")
    (folder / "adapter.yaml").write_text(
        "adapter: example-host\nrole: code_host\noperations: []\nsetup:\n"
        "  - id: made-up-key\n    text: Add a made-up deploy key.\n    done_check: The key is listed.\n")
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "adapters" / role, *real(role)])
    used = setup_todos.used_services
    monkeypatch.setattr(setup_todos, "used_services",
                        lambda t, r: list(dict.fromkeys([*used(t, r), "code_host"])))
    return "setup:code-host-example-host:made-up-key"


def test_remove_raises_a_shared_setup_step_once(tmp_path, shared_step):
    root = build(tmp_path)
    scopes = {t["scope"] for f in ("dev", "content")
              for t in ok(root, "orchestrator", "setup", "todos", "--factory", f)["todos"] if t["topic"] == shared_step}
    assert scopes == {"code-host-example-host"}  # both factories list it under one topic
    todo_request(root, shared_step)
    code, out = propose_remove(root, tmp_path)
    assert code == 0, out
    topics = [t["topic"] for t in read_change(root, out["id"])[0]["remove"]["todos"]]
    assert topics.count(shared_step) == 1
    assert len(topics) == len(set(topics))
