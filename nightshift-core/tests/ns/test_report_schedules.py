"""core-follow-ups-2 T1: report schedules only after an applied change switched them on (acceptance check 1).

A made-up project through the real change path. The daily report and the weekly review are listed in
status/schedules.json only once an applied change recorded them in ``schedules_on``: init, or a change
that sets a time nightshift.yaml didn't have. A time in the config alone never lists one.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apply"))
from apply_helpers import approve, block, drive, nightshift_yaml, ok, run, validate, write  # noqa: E402
from nslib import apply as apply_mod  # noqa: E402
from nslib import records  # noqa: E402
from nslib.effective import find_change, read_change  # noqa: E402

PRINCIPLES = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n"


@pytest.fixture
def files(tmp_path):
    top = tmp_path / "project-files"
    top.mkdir()
    (top / "principles.md").write_text(PRINCIPLES)
    return top


def init(files, **times) -> tuple[Path, str]:
    root = files / "nightshift"
    text = nightshift_yaml(steward="07:00", **times)
    if "daily_report" not in times:  # the made-up config has one; this project starts without
        cfg = records.parse_yaml(text)
        cfg.pop("daily_report", None)
        text = records.dump_yaml(cfg)
    body = write(files.parent / "init.md", {"short": "Set up nightshift"},
                 block("nightshift.yaml", text) + "\n" + block("principles.md", PRINCIPLES))
    out = ok(root, "orchestrator", "init", "--from", body)
    assert validate(root, out["change"])[0] == 0
    approve(root, out["change"], out["hash"])
    drive(root, out["change"])
    return root, out["change"]


def change_config(root, files, tag, **set_keys) -> str:
    """A project change to nightshift.yaml, approved by the owner on its card and applied."""
    cfg = records.parse_yaml((root / "nightshift.yaml").read_text())
    cfg.update(set_keys)
    req = write(files.parent / f"{tag}.md", {"command": f"set {tag}", "short": f"Set {tag}"},
                block("nightshift.yaml", records.dump_yaml(cfg)))
    p = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert validate(root, p["id"])[0] == 0, validate(root, p["id"])[1]
    if p["class"] == "loosen":
        approve(root, p["id"], p["hash"])
    drive(root, p["id"])
    return p["id"]


def steward(root) -> list[tuple]:
    ok(root, "orchestrator", "status", "rebuild", "--only", "schedules")
    return [(s["id"], s["on"], s["change"]) for s in records.read_json(root / "status/schedules.json")["schedules"]
            if s["role"] == "steward"]


def schedules_check(root) -> list[str]:
    code, out = run(root, "steward", "steward", "check", "--only", "schedules")
    assert code == (1 if out.get("flags") else 0), out  # exit 1 only for flags
    return [f["what"] for f in out.get("flags") or []]


def test_init_switches_on_every_time_it_sets(files):
    root, cid = init(files, daily_report="07:30", weekly_review="Mon 08:00")
    assert read_change(root, cid)[0]["schedules_on"] == ["steward", "daily_report", "weekly_review"]
    assert steward(root) == [("project:steward:07:00", True, cid), ("project:steward:07:30", True, cid),
                             ("project:steward:Mon 08:00", True, cid)]
    assert schedules_check(root) == []


def test_config_times_alone_list_only_the_daily_run(files):
    """A project initialised before this version: its init recorded no schedules_on, and its config
    holds both report times. Only the daily run is listed, and the steward's check doesn't flag the two."""
    root, cid = init(files, daily_report="07:30", weekly_review="Mon 08:00")
    path = find_change(root, cid)
    fields, body = records.split_front_matter(path.read_text())
    del fields["schedules_on"]
    path.write_text(records.join_front_matter(fields, body))
    # status/schedules.json still lists the two from before: the check, on the same list, flags them.
    flagged = schedules_check(root)
    assert len(flagged) == 2 and all("not in the config" in f for f in flagged), flagged
    assert steward(root) == [("project:steward:07:00", True, cid)]
    assert schedules_check(root) == []
    # A later change that leaves the report times as they are switches neither on.
    other = change_config(root, files, "threads", threads_max=5)
    assert read_change(root, other)[0]["schedules_on"] == []
    assert [s[0] for s in steward(root)] == ["project:steward:07:00"]
    # An approved change that sets a time the config didn't have switches that one on.
    on = change_config(root, files, "review", weekly_review="Tue 08:00")
    assert read_change(root, on)[0]["schedules_on"] == ["weekly_review"]
    assert steward(root) == [("project:steward:07:00", True, cid), ("project:steward:Tue 08:00", True, on)]
    assert schedules_check(root) == []


def test_an_approved_change_switches_a_report_on(files):
    root, cid = init(files)
    assert read_change(root, cid)[0]["schedules_on"] == ["steward"]
    assert [s[0] for s in steward(root)] == ["project:steward:07:00"]
    on = change_config(root, files, "report", daily_report="09:00")
    fields = read_change(root, on)[0]
    assert fields["schedules_on"] == ["daily_report"] and fields.get("approval")
    assert steward(root) == [("project:steward:07:00", True, cid), ("project:steward:09:00", True, on)]
    # The change is applied once: a repeat of its steps keeps what it recorded.
    ok(root, "orchestrator", "change", "apply", on)
    assert read_change(root, on)[0]["schedules_on"] == ["daily_report"]


def test_after_remove_they_stay_listed_but_off_until_a_later_init(files, monkeypatch):
    root, cid = init(files, daily_report="07:30", weekly_review="Mon 08:00")
    monkeypatch.setattr(apply_mod, "removed", lambda r: "orchestrator-20261230T110000Z-rmv1")
    listed = steward(root)
    assert [(i, on) for i, on, _ in listed] == [("project:steward:07:00", False), ("project:steward:07:30", False),
                                                ("project:steward:Mon 08:00", False)]
    assert schedules_check(root) == []
