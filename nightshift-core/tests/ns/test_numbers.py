"""number give | find | rebuild, including a rebuild after a simulated compaction."""

import pytest

from nslib import ledger, numbers
from nslib.records import join_front_matter, make_ctx

from ns_helpers import request_body


def make_request(run, write_file, **over):
    path = write_file("req.md", join_front_matter(request_body(**over)))
    code, out = run("--role", "dev-lead", "record", "write", "request", "--from", path)
    assert code == 0, out
    return out["id"]


def test_give_find_and_refuse_second(run, ns_root, write_file):
    r1 = make_request(run, write_file)
    r2 = make_request(run, write_file, short="Second")
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", r1, "--hash", "b" * 64, "--card", "dec_1")
    assert code == 0, out
    assert out["number"] == "R-1"
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", r2, "--hash", "b" * 64)
    assert out["number"] == "R-2"
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", r1, "--hash", "b" * 64)
    assert code == 3 and "R-1" in out["error"]["message"]
    code, out = run("number", "find", "R-1")
    assert code == 0 and out["for"] == r1 and out["hash"] == "b" * 64
    asked = sorted(ledger.events(ns_root, kind="asked"), key=lambda e: e["number"])
    assert asked[0]["card"] == "dec_1" and asked[0]["source"] == {"kind": "card", "id": "dec_1"}
    assert asked[1]["source"] == {"kind": "file", "id": f"requests/{r2}.md"}
    code, out = run("number", "find", "R-9")
    assert code == 4


def test_writer_unknown_request_and_stage2(run, write_file):
    r1 = make_request(run, write_file)
    code, out = run("--role", "dev-lead", "number", "give", "R", "--for", r1, "--hash", "b" * 64)
    assert code == 3
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", "dev-lead-20261230T100000Z-none", "--hash", "b" * 64)
    assert code == 4
    code, out = run("--role", "orchestrator", "number", "give", "L", "--for", r1, "--hash", "b" * 64)
    assert code == 3  # only the steward gives L-numbers (learning T2)


def test_rebuild_after_compaction(run, ns_root, write_file):
    """A fresh orchestrator with no memory rebuilds the same map and never reuses a number."""
    ids = [make_request(run, write_file, short=f"Req {i}") for i in range(4)]
    given = {}
    for rid in ids[:3]:
        code, out = run("--role", "orchestrator", "number", "give", "R", "--for", rid, "--hash", "b" * 64)
        given[out["number"]] = rid
    # "compaction": nothing in memory survives; only the files remain
    import importlib
    importlib.reload(numbers)
    code, out = run("number", "rebuild")
    assert code == 0, out
    assert {n: v["for"] for n, v in out["numbers"].items()} == given
    assert out["next"] == {"R": 4, "L": 1, "P": 1}
    code, out = run("--role", "orchestrator", "number", "give", "R", "--for", ids[3], "--hash", "b" * 64)
    assert out["number"] == "R-4"


def test_rebuild_flags_a_number_given_twice(run, ns_root, write_file):
    r1 = make_request(run, write_file)
    r2 = make_request(run, write_file, short="Other")
    run("--role", "orchestrator", "number", "give", "R", "--for", r1, "--hash", "b" * 64)
    # a hand-written duplicate, as a confused agent might write it
    ctx = make_ctx(ns_root, role="orchestrator")
    ledger.append(ctx, "asked", factory="development", source="card:x", hash="b" * 64,
                  fields={"number": "R-1", "request": r2})
    code, out = run("number", "rebuild")
    assert code == 1
    assert out["problems"][0]["problem"] == "number given twice"
    assert out["next"]["R"] == 2
