"""core-follow-ups-5 T1: the dry run matches the real run, one request per source, a cap per run
(acceptance check 1).

The first live run on 0.2.0 (31 Dec, 04:21Z) filed 83 requests where its dry run said 1: 82 approvals left to
confirm by the run before (23:35Z) each became a "still unconfirmed after a second run" flag and a request of
its own, and `steward check` didn't compute those flags at all. LIVE below is what that run read, copied from
the project's steward/latest.json at the time: the 82 entries' event ids and their ledger paths, as they were.
The two sources they cite (one owner message for 81, one card for 1) are replaced by made-up ids; no message
text, name or thread id is kept.
"""
import json
from pathlib import Path

import pytest

from steward_support import NOW, code_host, ctx

from nslib import classify, records, steward

ROOT = Path(__file__).resolve().parents[2]
PREV_RUN = "2026-12-29T23:35:33Z"  # the run before, moved one day back to sit before this fixture's NOW
CARD = {"kind": "card", "id": "dec_01ExampleCardOne"}
MESSAGE = {"kind": "message", "id": "cmsg_01ExampleOwnerMessage"}
LIVE_CARD = ["orchestrator-20261230T125520Z-8u03"]
LIVE_MESSAGE = """
135201Z-2o3w 140431Z-prx3 140438Z-i3nb 140533Z-kbod 140550Z-uawl 141131Z-j9fo 141141Z-nzw9 141141Z-6sfq 141244Z-8756
141458Z-7m60 141622Z-9831 141857Z-3glf 142026Z-453d 142257Z-lesz 142356Z-7uft 142522Z-am9h 143437Z-d3ig 143504Z-52ha
143922Z-1z8z 143937Z-kvzt 143937Z-wlb9 144354Z-y5zt 144410Z-95w1 145930Z-njij 150155Z-5b44 150550Z-vxbo 150953Z-gej1
151011Z-6p3h 151011Z-p8j3 151012Z-70tm 151012Z-milu 151647Z-p7fq 151709Z-xgi2 152205Z-riyf 152803Z-bo7o 153202Z-26ni
154058Z-79nh 154808Z-natm 155313Z-97lr 155756Z-gn64 160529Z-vmi1 161735Z-2cow 162006Z-ru9e 162425Z-viuv 163404Z-g82f
163431Z-4lcp 164212Z-mdm7 164239Z-1g1x 164548Z-osjc 165601Z-qeid 170229Z-giyh 170622Z-1mwi 170652Z-v86y 171610Z-2vwd
171640Z-we23 171641Z-zbkg 172737Z-9pg9 172809Z-n2mx 173027Z-sukf 173058Z-9jm1 173807Z-92lt 173840Z-k3oc 174539Z-n1g6
174851Z-gmxb 174925Z-pgwm 175849Z-d6qg 175926Z-w31k 180244Z-d2t2 180715Z-x1t9 181555Z-j29w 182009Z-te36 182154Z-buhu
183553Z-v605 184311Z-vvzd 184743Z-mcj4 185745Z-d2ay 185926Z-db6x 190244Z-5wsw 190558Z-3phi 191254Z-6rhw 192035Z-01oe
"""
LIVE_MESSAGE = [f"orchestrator-20261230T{x}" for x in LIVE_MESSAGE.split()]


def entry(eid, source):
    return {"event": eid, "source": source, "path": f"ledger/2026-12/{eid}.md"}


def latest(root, to_confirm, run_at=PREV_RUN):
    d = root / "steward"
    d.mkdir(parents=True, exist_ok=True)
    (d / "latest.json").write_text(json.dumps({"skill": "0.2.0", "written_at": run_at, "run_at": run_at,
                                               "since": run_at, "checks": [], "flags": [], "proposals": [],
                                               "to_confirm": to_confirm}))


def check(root):
    """The dry run: steward check, which exits 1 with any flag; its result is the same either way."""
    try:
        return steward.cli(["check"], ctx(root))
    except Exception as exc:  # CheckFailed carries the result
        return exc.result


def run(root, now=NOW):
    return steward.cli(["run"], ctx(root, now=now))


def requests(root) -> dict:
    out = {}
    for p in sorted((root / "requests").glob("*.md")) if (root / "requests").is_dir() else []:
        fields, _ = records.read(p)
        out[fields["id"]] = fields
    return out


def set_cap(root, n):
    p = root / "nightshift.yaml"
    p.write_text(p.read_text() + f"steward_requests_per_run: {n}\n")


@pytest.fixture
def live(project):
    code_host(project, [])
    latest(project, [entry(e, CARD) for e in LIVE_CARD] + [entry(e, MESSAGE) for e in LIVE_MESSAGE])
    return project


# --------------------------------------------------------------------------


def test_the_live_copy_holds_what_the_0421_run_read():
    assert len(LIVE_CARD) + len(LIVE_MESSAGE) == 82 and len(set(LIVE_MESSAGE)) == 81


def test_on_the_live_copy_the_dry_run_counts_the_requests_the_run_files(live):
    dry = check(live)
    carried = [f for f in dry["flags"] if "still unconfirmed after a second run" in f["what"]]
    assert len(carried) == 82  # the dry run now sees them, as the run does
    assert "work proposals" in dry["requests_left_out"]
    out = run(live)
    # The same terms: the dry run leaves out the work proposals' flags (it would have to file them), and
    # the run says how many of its requests aren't theirs.
    assert out["requests_without_proposals"] == dry["requests"]
    assert out["requests"] == len(requests(live)) >= dry["requests"]
    # 82 flags about two sources are two requests, not 82.
    mine = [f for f in out["flags"] if "still unconfirmed after a second run" in f["what"]]
    assert len(mine) == 82 and len({f["request"] for f in mine}) == 2
    by_request = {}
    for f in mine:
        by_request.setdefault(f["request"], []).append(f)
    for rid, flags in by_request.items():
        req = requests(live)[rid]
        assert req["kind"] == "ask-orchestrator" and req["role"] == "steward"
        for f in flags:
            assert f["what"].split()[1] in req["question"]  # every event is listed in its request
    # The report still lists every flag.
    fields, body = records.read(live / out["report"])
    assert len([f for f in fields["flags"] if "still unconfirmed" in f["what"]]) == 82
    assert body.count("still unconfirmed after a second run") == 82


def test_a_later_run_joins_the_open_request_of_the_same_source(live):
    first = run(live)
    before = set(requests(live))
    second = run(live, now="2026-12-31T07:00:00Z")
    assert set(requests(live)) == before and second["requests"] == 0
    assert {f["request"] for f in second["flags"] if "still unconfirmed" in f["what"]} == \
        {f["request"] for f in first["flags"] if "still unconfirmed" in f["what"]}


def eight_sources(root):
    code_host(root, [])
    latest(root, [entry(f"orchestrator-20261229T1{n}0000Z-ab0{n}", {"kind": "message", "id": f"cmsg_01ExampleSource{n}"})
                  for n in range(8)])


def test_past_the_cap_the_rest_share_one_summary_request(project):
    eight_sources(project)
    dry = check(project)
    out = run(project)
    flags = [f for f in out["flags"] if "still unconfirmed" in f["what"]]
    assert len(flags) == 8 and len(out["flags"]) == 10  # with the fixture's schedules and proposals flags
    reqs = requests(project)
    assert out["requests"] == len(reqs) == 6  # the cap of 5, plus one summary
    assert out["requests_without_proposals"] == dry["requests"] == 6
    [summary] = [r for r in reqs.values() if r["topic"] == steward.SUMMARY_TOPIC]
    over = [f for f in out["flags"] if f["request"] == summary["id"]]
    assert "steward/latest.json" in summary["question"]  # the newest report, never a count (release-fixes T2)
    assert len(over) == 10 - 5
    fields, _ = records.read(project / out["report"])
    assert len([f for f in fields["flags"] if "still unconfirmed" in f["what"]]) == 8  # the report lists all


def test_a_project_may_lower_the_cap(project):
    eight_sources(project)
    set_cap(project, 2)
    dry = check(project)
    out = run(project)
    assert out["requests"] == len(requests(project)) == 3  # two, then the summary
    assert out["requests_without_proposals"] == dry["requests"] == 3


def test_the_cap_can_only_go_down_without_the_owner():
    schema = json.loads((ROOT / "schemas" / "config" / "nightshift.schema.json").read_text())
    node = schema["properties"]["steward_requests_per_run"]
    assert (node["default"], node["minimum"], node["x-merge"]) == (5, 1, "down")

    def direction(before, after):
        d = classify.Diff()
        classify.compare(before, after, node, "nightshift.yaml", "steward_requests_per_run", d)
        return [r["direction"] for r in d.reasons]

    assert direction(None, 3) == ["tighten"] and direction(3, 2) == ["tighten"]
    assert direction(None, 8) == ["loosen"] and direction(2, 4) == ["loosen"] and direction(3, None) == ["loosen"]
    assert steward.requests_per_run({}) == 5 and steward.requests_per_run({"steward_requests_per_run": 2}) == 2
    assert steward.requests_per_run({"steward_requests_per_run": 0}) == 5  # invalid: the default holds
    config = (ROOT / "docs" / "config.md").read_text()
    assert config.count("`steward_requests_per_run`") == 1
