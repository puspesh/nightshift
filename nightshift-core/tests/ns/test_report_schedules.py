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
from nslib import ledger, records  # noqa: E402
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


def as_before_this_version(root, cid):
    """Make an applied change look like one from before this version: no schedules_on, and the hash
    (in its file and its ledger event) worked out without it, as it was then."""
    path = find_change(root, cid)
    fields, body = records.split_front_matter(path.read_text())
    del fields["schedules_on"]
    old_hash = fields["hash"]
    fields["hash"] = apply_mod.change_hash(fields, read_change(root, cid)[2])
    path.write_text(records.join_front_matter(fields, body))
    ev = next(e for e in ledger.events(root, kind="change") if e.get("change") == cid)
    ev_path = root / ev["path"]
    ev_path.write_text(ev_path.read_text().replace(old_hash, fields["hash"]))


def edit_field(root, cid, value):
    path = find_change(root, cid)
    fields, body = records.split_front_matter(path.read_text())
    fields["schedules_on"] = value
    path.write_text(records.join_front_matter(fields, body))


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
    as_before_this_version(root, cid)
    assert ok(root, "orchestrator", "config", "check-hash", "--all")["matches"] is True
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


def test_a_value_in_the_request_or_written_into_the_change_is_never_trusted(files):
    """The reviewer's case: config holds both times, the init recorded none. A change that leaves them as
    they are can't switch them on by a value in its request, nor by one written into its file before apply."""
    root, cid = init(files, daily_report="07:30", weekly_review="Mon 08:00")
    as_before_this_version(root, cid)
    cfg = records.parse_yaml((root / "nightshift.yaml").read_text())
    cfg["threads_max"] = 5
    req = write(files.parent / "threads.md", {"command": "set threads_max", "short": "Fewer threads",
                                              "schedules_on": ["daily_report", "weekly_review"]},
                block("nightshift.yaml", records.dump_yaml(cfg)))
    p = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert read_change(root, p["id"])[0]["schedules_on"] == []  # worked out, the request's value dropped
    edit_field(root, p["id"], ["daily_report", "weekly_review"])
    code, err = run(root, "orchestrator", "change", "apply", p["id"])
    assert code != 0 and "hash" in err["error"]["message"], err  # the field is inside the hash
    assert [s[0] for s in steward(root)] == ["project:steward:07:00"]


def test_status_rebuild_ignores_a_field_edited_after_apply(files):
    root, cid = init(files, daily_report="07:30", weekly_review="Mon 08:00")
    as_before_this_version(root, cid)
    other = change_config(root, files, "threads", threads_max=5)
    assert read_change(root, other)[0]["schedules_on"] == []
    edit_field(root, other, ["daily_report", "weekly_review"])
    assert steward(root) == [("project:steward:07:00", True, cid)]
    # The init edited the same way after its apply counts for nothing either.
    edit_field(root, cid, ["steward", "daily_report", "weekly_review"])
    assert [s[0] for s in steward(root)] == ["project:steward:07:00"]
    assert schedules_check(root) == []


def test_a_no_card_change_with_the_field_and_a_matching_hash_written_in_is_refused(files):
    """The reviewer's round-2 route: a tightening needs no card, so nothing outside the file holds its
    hash. With schedules_on and a hash that matches it written in, apply works the list out again
    from the files and refuses."""
    root, cid = init(files, daily_report="07:30", weekly_review="Mon 08:00")
    as_before_this_version(root, cid)
    cfg = records.parse_yaml((root / "nightshift.yaml").read_text())
    cfg["threads_max"] = 5
    req = write(files.parent / "threads.md", {"command": "set threads_max", "short": "Fewer threads"},
                block("nightshift.yaml", records.dump_yaml(cfg)))
    p = ok(root, "orchestrator", "change", "propose", "--project", "--from", req)
    assert p["class"] == "tighten"
    path = find_change(root, p["id"])
    fields, body = records.split_front_matter(path.read_text())
    fields["schedules_on"] = ["daily_report", "weekly_review"]
    fields["hash"] = apply_mod.change_hash(fields, read_change(root, p["id"])[2])
    path.write_text(records.join_front_matter(fields, body))
    validate(root, p["id"])
    code, err = run(root, "orchestrator", "change", "apply", p["id"])
    assert code == 3 and "switches on" in err["error"]["message"], err
    assert read_change(root, p["id"])[0]["status"] == "proposed"
    assert [s[0] for s in steward(root)] == ["project:steward:07:00"]
