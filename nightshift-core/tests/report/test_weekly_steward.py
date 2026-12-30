"""The weekly review's steward parts (plan steward-full, T6).

What keeps going wrong (steward and review findings on 3 or more days, each
once), Actions proposed for auto (approved, declined or open) and Cleanups
(done or open). The project is the made-up one from test_daily.py.
"""
from test_daily import Project  # noqa: F401  (the fixture's project)
from test_weekly import at, iso, p, part, run, run_record, steward_report  # noqa: F401

from nslib import report


def review_step(day, note, hour=12):
    return {"stage": "review", "at": iso(at(day, hour)), "note": note}


def request(p, rid, topic, day, **fields):
    p.md(f"requests/{rid}.md", {"id": rid, "kind": "question", "topic": topic, "written_at": iso(at(day)),
                                "factory": "website", **fields})


def test_steward_and_review_findings_on_three_days_each_show_once(p):
    for d in ("2026-12-28", "2026-12-30", "2027-01-02"):
        steward_report(p, d, [{"check": "records", "what": "intake file misses its source", "factory": "website"},
                              {"check": "records", "what": "intake file misses its source", "factory": "website"}])
    steward_report(p, "2026-12-29", [{"check": "commits", "what": "merge with no ledger event"}])  # 1 day only
    run_record(p, "website", "web-lead-20261229T120000Z-ru01", iso(at(1)), timeline=[
        review_step(0, "finding: alt text missing"), review_step(0, "finding: alt text missing", 15),
        review_step(2, "finding: alt text missing"), review_step(4, "finding:alt text missing"),
        review_step(1, "passed"),                                    # not a finding
        {"stage": "build", "at": iso(at(3)), "note": "finding: alt text missing"},  # not a review
        review_step(8, "finding: alt text missing")])                # next week
    _, _, body = run(p.root)
    assert part(body, "What keeps going wrong") == [
        "- review: alt text missing (website), on 3 days",
        "- steward records: intake file misses its source (website), on 3 days"]
    assert part(body, "Rules that keep being broken") == []


def test_two_days_is_not_a_pattern(p):
    run_record(p, "website", "web-lead-20261229T120000Z-ru02", iso(at(1)),
               timeline=[review_step(0, "finding: slow page"), review_step(1, "finding: slow page")])
    _, _, body = run(p.root)
    assert part(body, "What keeps going wrong") == []


def test_auto_proposals_show_approved_declined_and_open(p):
    request(p, "steward-20261228T070000Z-au01", "propose auto: website:publish_post", 0)
    request(p, "steward-20261228T070000Z-au02", "propose auto: website:env_var_change", 0)
    request(p, "steward-20261229T070000Z-au03", "propose auto: dev:merge_code_pr", 1)
    request(p, "steward-20261230T070000Z-au04", "propose auto: dev:send_mail", 2)
    request(p, "steward-20261221T070000Z-au05", "propose auto: dev:old_one", -7)  # last week
    p.event("answer", written=iso(at(1)), request="steward-20261228T070000Z-au01", answer="approved")
    p.event("answer", written=iso(at(1)), request="steward-20261228T070000Z-au02", answer="rejected: not yet")
    p.event("withdrawn", written=iso(at(2)), request="steward-20261229T070000Z-au03", reason="no longer needed")
    _, _, body = run(p.root)
    assert part(body, "Actions proposed for auto") == [
        "- dev:merge_code_pr: declined",
        "- dev:send_mail: open",
        "- website:env_var_change: declined",
        "- website:publish_post: approved"]


def test_cleanups_show_done_or_open(p):
    request(p, "steward-20261228T070000Z-cl01", "steward-cleanups-0a1b", 0,
            question="1 branch(es) and draft PR(s) older than 14 days with no open task: app: branch spike/x "
                     "(evidence: list_branches)")
    request(p, "steward-20261230T070000Z-cl02", "steward-cleanups-2c3d", 2,
            question="2 branch(es) and draft PR(s) older than 14 days with no open task: app: branch y; app: branch z")
    request(p, "steward-20261230T070000Z-ot01", "steward-records-4e5f", 2, question="not a cleanup")
    p.event("answer", written=iso(at(3)), request="steward-20261228T070000Z-cl01", answer="done")
    _, _, body = run(p.root)
    assert part(body, "Cleanups") == [
        "- 1 branch(es) and draft PR(s) older than 14 days with no open task: app: branch spike/x: done",
        "- 2 branch(es) and draft PR(s) older than 14 days with no open task: app: branch y; app: branch z: open"]


def test_a_quiet_week_stays_one_line(p):
    _, fields, body = run(p.root)
    assert body.strip().splitlines()[-1] == report.EMPTY_WEEK
    assert fields["lines"] == 1
    for name in ("What keeps going wrong", "Actions proposed for auto", "Cleanups"):
        assert part(body, name) == []


def test_the_review_finding_prefix_is_defined_once():
    assert report.FINDING == "finding:"
    assert list(report.WEEK_PARTS)[-3:] == ["What keeps going wrong", "Actions proposed for auto", "Cleanups"]
