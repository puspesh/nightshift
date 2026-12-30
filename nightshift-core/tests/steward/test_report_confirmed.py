"""steward run keeps ``confirmed`` in its report (switch-on-fixes, gap 2).

An approval the steward confirmed by reading its source is listed under
``confirmed`` in the report and in steward/latest.json, so the report shows
which approvals were checked at their source.
"""
import json
from pathlib import Path

from steward_support import code_host, ctx, event

from nslib import records, steward


def approval(root, source, now="2026-12-30T06:00:00Z"):
    return event(root, "approval", source=source, now=now, fields={
        "for": "merge", "request": "dev-lead-20261229T090000Z-abcd", "approved_by": "owner"})


def test_an_approval_confirmed_at_source_is_listed_in_the_report(project, tmp_path):
    code_host(project, [])
    eid = approval(project, "card:dec-1")
    own = tmp_path / "own.md"
    own.write_text("---\n" + records.dump_yaml({"confirmed": [eid]}) + "---\n")

    out = steward.cli(["run", "--from", str(own)], ctx(project))

    assert out["to_confirm"] == []
    fields, body = records.read(Path(project) / out["report"])
    assert fields["confirmed"] == [eid]
    assert eid in body
    latest = json.loads((Path(project) / "steward" / "latest.json").read_text())
    assert latest["confirmed"] == [eid]


def test_a_run_with_nothing_confirmed_lists_none(project):
    code_host(project, [])
    approval(project, "card:dec-1")

    out = steward.cli(["run"], ctx(project))

    fields, _ = records.read(Path(project) / out["report"])
    assert fields["confirmed"] == [] and len(out["to_confirm"]) == 1
