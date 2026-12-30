"""tasks from-plan: tasks made from a work plan's table (docs/plan-tasks.md)."""

import pytest

from nslib import CheckFailed, Refused, UsageError

HEAD = "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
V1 = [
    "| T1 | Add the pricing page | build | site/pricing/** | | page renders signed out | M |",
    "| T2 | Review the pricing page | review | | T1 | reviewer passes | S |",
    "| T3 | Write the launch post | build | posts/launch.md | T1; website:pricing-live; decision:D2 | post links the page | S |",
    "| T4 | Old idea | research | | | notes written | S |",
]


@pytest.fixture
def plan(tmp_path):
    def _write(rows, name="work-plan.md", head=HEAD, before="# Work plan\n\n| a | b |\n|---|---|\n| x | y |\n\n"):
        p = tmp_path / name
        p.write_text(before + "## Tasks\n\n" + head + "\n".join(rows) + "\n\n## Waves\n\ntext\n")
        return str(p)
    return _write


def from_plan(tasks, path, version, role="dev-lead", n=1):
    return tasks("from-plan", "--plan", path, "--slug", "pricing-page", "--version", str(version),
                 "--lead-number", str(n), role=role)


def ids(tasks, stage=None):
    argv = ["list", "--factory", "development"] + (["--stage", stage] if stage else [])
    return sorted(t["id"] for t in tasks(*argv)["tasks"])


def test_v1_creates_one_task_per_row(tasks, plan):
    out = from_plan(tasks, plan(V1), 1)
    assert out["created"] == [f"pricing-page/v1/T{i}" for i in (1, 2, 3, 4)] and out["unchanged"] is False
    t3 = tasks("get", "pricing-page/v1/T3")["task"]
    assert t3["depends"] == ["pricing-page/v1/T1"]
    assert t3["waits_on"] == ["website:pricing-live", "decision:D2"]
    assert (t3["kind"], t3["size"], t3["touches"], t3["checks"]) == ("build", "S", ["posts/launch.md"], ["post links the page"])
    assert t3["done_when"] == "post links the page" and t3["stage"] == "ready" and t3["plan_version"] == 1
    # The same version again changes nothing.
    again = from_plan(tasks, plan(V1), 1)
    assert again["unchanged"] is True and not again["created"]


def test_same_version_with_a_changed_table_is_refused(tasks, plan):
    from_plan(tasks, plan(V1), 1)
    changed = V1[:1] + ["| T2 | Review the pricing page | review | | T1 | two reviewers pass | S |"] + V1[2:]
    with pytest.raises(Refused, match="v2"):
        from_plan(tasks, plan(changed), 1)


@pytest.mark.parametrize("row,problem", [
    ("| T5 | | build | | | ok | S |", "missing title"),
    ("| T5 | Thing | build | | | | S |", "missing checks"),
    ("| T1 | Again | build | | | ok | S |", "id repeated"),
    ("| T5 | Thing | paint | | | ok | S |", "unknown kind"),
    ("| T5 | Thing | build | | | ok | XL |", "unknown size"),
    ("| T5 | Thing | build | | T9 | ok | S |", "isn't in the table"),
    ("| T5 | Thing | build | | whenever | ok | S |", "is not T<n>"),
    ("| 5 | Thing | build | | | ok | S |", "id must be"),
    ("| T5 | Thing | build | site/pricing/index.html | | ok | S |", "touches the same path as"),
    ("| T5 | " + "x" * 80 + " | build | | | ok | S |", "under 80"),
])
def test_bad_rows_refused_and_nothing_created(tasks, plan, row, problem):
    with pytest.raises(CheckFailed) as err:
        from_plan(tasks, plan(V1 + [row]), 1)
    assert any(problem in f["problem"] for f in err.value.result["findings"]), err.value.result
    assert ids(tasks) == []


def test_dependency_loop_refused(tasks, plan):
    rows = ["| T1 | A | build | | T2 | ok | S |", "| T2 | B | build | | T1 | ok | S |"]
    with pytest.raises(CheckFailed) as err:
        from_plan(tasks, plan(rows), 1)
    assert any("loop" in f["problem"] for f in err.value.result["findings"])


def test_overlapping_touches_fine_when_chained(tasks, plan):
    rows = V1 + ["| T5 | Tweak pricing copy | build | site/pricing/copy.md | T2 | ok | S |"]
    assert "pricing-page/v1/T5" in from_plan(tasks, plan(rows), 1)["created"]


def test_table_needs_the_exact_header_under_tasks(tasks, plan):
    with pytest.raises(UsageError, match="no task table"):
        from_plan(tasks, plan(V1, head="| id | title | kind |\n|---|---|---|\n"), 1)


def test_only_the_lead_runs_it(tasks, plan):
    with pytest.raises(Refused):
        from_plan(tasks, plan(V1), 1, role="coder-1")
    with pytest.raises(Refused, match="stale"):
        from_plan(tasks, plan(V1), 1, n=4)


def test_v2_carries_pauses_creates_and_supersedes(tasks, plan):
    from_plan(tasks, plan(V1), 1)
    tasks("update", "pricing-page/v1/T1", "--lead-number", "1", "--stage", "build", "--set", "owner=coder-1")
    tasks("close", "pricing-page/v1/T4", "--lead-number", "1")  # done: never changed
    tasks("create", "--lead-number", "1", "--set", "id=pricing-page/v1/T1.1", "--set", "title=Split part",
          "--set", "done_when=part works", "--set", "decision=D4")
    v2 = [
        "| T1 | Add the pricing page | build | site/pricing/** | | page renders signed out; prices match | M |",
        "| T2 | Review the pricing page again | review | | T1 | reviewer passes | S |",
        "| T4 | Old idea | research | | | notes written | S |",
        "| T5 | Add a FAQ | doc | site/faq.md | | faq lists 5 questions | S |",
    ]
    out = from_plan(tasks, plan(v2, name="v2.md"), 2)
    assert out["paused"] == ["pricing-page/v2/T1", "pricing-page/v2/T1.1"]
    assert sorted(out["carried"]) == ["pricing-page/v2/T2", "pricing-page/v2/T4"]
    assert out["created"] == ["pricing-page/v2/T5"]
    assert out["superseded"] == ["pricing-page/v1/T3"] and out["compared_with"] == "v1"

    t1 = tasks("get", "pricing-page/v2/T1")
    assert t1["task"]["stage"] == "build" and t1["task"]["owner"] == "coder-1"
    assert t1["task"]["blocked"] is True and "plan:pricing-page/v2" in t1["task"]["waits_on"]
    assert t1["task"]["carried_from"] == "pricing-page/v1/T1"
    assert [h["change"] for h in t1["history"]][:2] == ["created", "stage ready -> build"]
    assert t1["history"][-1]["change"] == "created from pricing-page/v1/T1"
    assert tasks("get", "pricing-page/v2/T2")["task"]["title"] == "Review the pricing page again"
    assert tasks("get", "pricing-page/v2/T2")["task"]["blocked"] is False
    split = tasks("get", "pricing-page/v2/T1.1")["task"]
    assert split["plan_task"] == "pricing-page/v2/T1" and split["decision"] == "D4"

    old = {i: tasks("get", f"pricing-page/v1/{i}")["task"] for i in ("T1", "T2", "T3", "T4")}
    assert old["T1"]["closed_reason"] == "carried to v2"
    assert old["T3"]["closed_reason"] == "superseded by v2"
    assert old["T4"]["closed_reason"] == "done" and len(tasks("get", "pricing-page/v1/T4")["history"]) == 2
    t4 = tasks("get", "pricing-page/v2/T4")["task"]
    assert t4["stage"] == "done" and t4["closed_reason"] == "done in v1"

    # Once the lead has checked the work against the new row, it unblocks; plan blocks go, others stay.
    tasks("update", "pricing-page/v2/T1", "--lead-number", "1", "--unblock")
    assert tasks("get", "pricing-page/v2/T1")["task"]["waits_on"] == []

    # An older version can't be read after a newer one.
    with pytest.raises(Refused, match="older"):
        from_plan(tasks, plan(V1), 1)


def test_crash_before_the_closes_is_finished_by_running_again(tasks, plan, monkeypatch):
    from_plan(tasks, plan(V1), 1)
    v2 = V1[:3]  # T4 removed
    store_cls = tasks.adapter.FileStore
    real_close = store_cls.close

    def crash(*a, **k):
        raise RuntimeError("crash")

    monkeypatch.setattr(store_cls, "close", crash)
    with pytest.raises(RuntimeError):
        from_plan(tasks, plan(v2, name="v2.md"), 2)
    assert len(ids(tasks)) == 7 and ids(tasks, "done") == []
    monkeypatch.setattr(store_cls, "close", real_close)
    out = from_plan(tasks, plan(v2, name="v2.md"), 2)
    assert out["superseded"] == ["pricing-page/v1/T4"] and not out["created"] and not out["carried"]
    assert ids(tasks, "done") == [f"pricing-page/v1/T{i}" for i in (1, 2, 3, 4)]
    assert from_plan(tasks, plan(v2, name="v2.md"), 2)["unchanged"] is True


def test_kinds_added_by_the_factory_type(tasks, plan, project):
    rows = V1 + ["| T5 | Draft the post | draft | posts/draft.md | | draft reads well | S |"]
    with pytest.raises(CheckFailed):
        from_plan(tasks, plan(rows), 1)
    tdir = project / "factories" / "development" / "type"
    tdir.mkdir()
    (tdir / "type.yaml").write_text("type: example\ntask_kinds: [draft]\n")
    (project / "factories" / "development" / "factory.yaml").write_text("factory: development\n")
    wdir = project / "factories" / "website" / "type"  # T3 depends on website:pricing-live
    wdir.mkdir()
    (wdir / "type.yaml").write_text("type: example\nprovides: [pricing-live]\n")
    (project / "factories" / "website" / "factory.yaml").write_text("factory: website\n")
    assert "pricing-page/v1/T5" in from_plan(tasks, plan(rows), 1)["created"]
    assert tasks("get", "pricing-page/v1/T5")["task"]["kind"] == "draft"


def _configure(project, scope, provides=None):
    """Give development (and website) a type with a scope, so from-plan checks against the rules."""
    for f, extra in (("development", f"scope: {scope}\n"), ("website", f"provides: {provides or []}\n")):
        tdir = project / "factories" / f / "type"
        tdir.mkdir(exist_ok=True)
        (tdir / "type.yaml").write_text("type: example\n" + extra)
        (project / "factories" / f / "factory.yaml").write_text(f"factory: {f}\n")


def test_touches_must_be_inside_the_scope(tasks, plan, project):
    _configure(project, "{app: [\"site/**\", \"posts/**\"]}", ["pricing-live"])
    rows = V1[:3] + ["| T5 | Stray | build | infra/main.tf | | plan ok | S |"]
    with pytest.raises(CheckFailed) as e:
        from_plan(tasks, plan(rows), 1)
    assert e.value.result["findings"] == [{"row": "T5", "problem": "touch 'infra/main.tf' is outside the area's scope"}]
    assert from_plan(tasks, plan(V1[:3]), 1)["created"]  # one place: bare paths are in it


def test_touches_name_their_place_when_the_scope_has_several(tasks, plan, project):
    _configure(project, "{app: [\"site/**\"], blog: [\"posts/**\", \"site/**\"]}", ["pricing-live"])
    with pytest.raises(CheckFailed) as e:
        from_plan(tasks, plan(V1[:3]), 1)
    assert {f["problem"].split(" (")[0] for f in e.value.result["findings"]} == {
        "touch 'site/pricing/**' must name its place", "touch 'posts/launch.md' must name its place"}
    rows = [V1[0].replace("site/pricing/**", "app:site/pricing/**"), V1[1],
            V1[2].replace("posts/launch.md", "blog:posts/launch.md"),
            "| T6 | Same path, other place | build | blog:site/pricing/x.md | | ok | S |"]
    out = from_plan(tasks, plan(rows), 1)  # T6 doesn't clash with T1: another place
    assert "pricing-page/v1/T6" in out["created"]
    assert tasks("get", "pricing-page/v1/T1")["task"]["touches"] == ["app:site/pricing/**"]


def test_depends_on_a_name_the_other_factory_does_not_provide(tasks, plan, project):
    _configure(project, "{app: [\"**\"]}", ["something-else"])
    with pytest.raises(CheckFailed) as e:
        from_plan(tasks, plan(V1[:3]), 1)
    assert e.value.result["findings"] == [
        {"row": "T3", "problem": "depends on website:pricing-live: website doesn't provide 'pricing-live'"}]
    rows = [V1[0], V1[1], V1[2].replace("website:pricing-live", "shop:pricing-live")]
    with pytest.raises(CheckFailed) as e:
        from_plan(tasks, plan(rows), 1)
    assert e.value.result["findings"][0]["problem"] == "depends on shop:pricing-live: no factory 'shop'"
    assert ids(tasks) == []  # nothing was created
