"""The packaged skill: valid for upload as a claude.ai skill, complete, and runnable on its own."""

import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from e2e_support import SOURCE, build_and_unpack, package


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))


def test_zip_has_one_top_folder_named_like_the_skill(built):
    zpath, _ = built
    names = zipfile.ZipFile(zpath).namelist()
    assert names and all(n.startswith("nightshift-core/") for n in names)
    assert "nightshift-core/SKILL.md" in names


def test_skill_md_passes_the_upload_rules(built):
    _, skill = built
    text = (skill / "SKILL.md").read_text()
    assert package.check_skill_md(text, skill.name) == []
    fm = package.front_matter(text)
    assert set(fm) == {"name", "description"}
    assert fm["name"] == "nightshift-core" and len(fm["description"]) <= package.DESCRIPTION_MAX


@pytest.mark.parametrize("bad, problem", [
    ("name: Nightshift_Core", "lowercase"),
    ("name: claude-helper", "reserved word"),
    ("name: other-name", "must match the folder"),
    ("name: nightshift-core\nversion: 1", "not in the skills specification"),
    ("name: nightshift-core\ndescription: " + "x" * 1025, "over 1024"),
    ("name: nightshift-core\ndescription: use <this>", "angle brackets"),
])
def test_upload_rules_catch_bad_front_matter(bad, problem):
    text = "---\n" + bad + ("" if "description" in bad else "\ndescription: ok") + "\n---\n# x\n"
    problems = package.check_skill_md(text, "nightshift-core")
    assert any(problem in p for p in problems), problems


def test_every_link_and_size_limit_holds(built):
    _, skill = built
    files = package.read_package(skill)
    assert package.check_files(files) == []
    assert sum(len(b) for b in files.values()) < package.SIZE_MAX
    assert (skill / "SKILL.md").read_text().count("\n") < package.SKILL_MD_MAX_LINES


def test_package_holds_what_runs_without_a_repo(built):
    _, skill = built
    for rel in ("scripts/ns.py", "VERSION", "CHANGELOG.md", "SOURCE.yaml", "docs/cli.md", "docs/formats.md",
                "docs/config.md", "docs/adapters.md", "docs/plan-tasks.md", "schemas/records/request.json",
                "schemas/config/factory.schema.json", "registry/effects/merge_code_pr.yaml",
                "adapters/code_host/github/adapter.py", "adapters/task_store/files/adapter.py",
                "types/development/type.yaml", "roles/orchestrator.md", "commands/factory.md"):
        assert (skill / rel).is_file(), rel
    assert not list(skill.rglob("__pycache__")) and not (skill / "tests").exists()
    assert not (skill / "types" / "_sketches").exists()
    assert f'commit: "{SOURCE["commit"]}"' in (skill / "SOURCE.yaml").read_text()


def test_package_holds_the_control_page_and_check_finds_it(built, tmp_path):
    zpath, skill = built
    page = package.CORE / "control-page"
    want = sorted(p.relative_to(page).as_posix() for p in page.rglob("*") if p.is_file())
    got = sorted(p.relative_to(skill / "control-page").as_posix() for p in (skill / "control-page").rglob("*") if p.is_file())
    assert got == want and "samples/days.json" in got  # page, state module and every sample day, byte for byte
    for rel in want:
        assert (skill / "control-page" / rel).read_bytes() == (page / rel).read_bytes(), rel
    files = package.read_package(zpath)
    assert package.check_files(files) == []
    for rel in package.CONTROL_PAGE:
        broken = {k: v for k, v in files.items() if k != rel}
        assert f"no {rel}: the control page is incomplete" in package.check_files(broken), rel
    # --check on the zip reports a missing page file
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(zpath) as src, zipfile.ZipFile(bad, "w") as dst:
        for n in src.namelist():
            if n != f"{package.NAME}/control-page/state.js":
                dst.writestr(n, src.read(n))
    out = subprocess.run([sys.executable, str(package.CORE / "tools" / "package.py"), "--check", str(bad)],
                         capture_output=True, text=True)
    assert out.returncode == 1 and "no control-page/state.js" in out.stdout


def test_a_broken_link_stops_the_build():
    files = {"SKILL.md": b"---\nname: nightshift-core\ndescription: ok\n---\nSee [x](roles/none.md).\n",
             "VERSION": b"0.1.0\n", "CHANGELOG.md": b"## 0.1.0\n", "scripts/ns.py": b""}
    assert any("points at nothing" in p for p in package.check_files(files))


def test_check_command_reads_the_zip(built):
    zpath, _ = built
    out = subprocess.run([sys.executable, str(package.CORE / "tools" / "package.py"), "--check", str(zpath)],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_build_is_reproducible(tmp_path, built):
    zpath, _ = built
    again = package.build(tmp_path / "again", src=SOURCE)
    assert again.read_bytes() == zpath.read_bytes()


# ---- change entries and the release step (core-follow-ups-5, scope item 10) ----------------------------

INTRO = "# Changelog\n\nVersions.\n\n"
OLD = "## 0.2.0\n\n### Before\n\n- Old.\n"
WAITING = "## Unreleased\n\n### From an older plan\n\n- Kept.\n\n"
EMPTY = "## Unreleased\n\n"  # the heading a release leaves (release-fixes, scope item 1)


def skill_folder(tmp_path, log=INTRO + WAITING + OLD, version="0.3.0", **entries):
    skill = tmp_path / "skill"
    (skill / "changelog.d").mkdir(parents=True)
    (skill / "VERSION").write_text(version + "\n")
    (skill / "CHANGELOG.md").write_text(log)
    (skill / "changelog.d" / "README.md").write_text("# Change entries\n")
    for name, text in entries.items():
        (skill / "changelog.d" / f"{name.replace('_', '-')}.md").write_text(text)
    return skill


def left(skill):
    return sorted(p.name for p in (skill / "changelog.d").iterdir())


def test_the_release_collects_every_entry_file_once_after_the_unreleased_ones(tmp_path):
    skill = skill_folder(tmp_path, plan_b_T10="### B ten\n\n- Ten.\n", plan_b_T2="### B two\n\n- Two.\n",
                         plan_a_T1="### A one\n\n- One.\n\n\n")
    assert package.release(skill) == ["plan-a-T1.md", "plan-b-T2.md", "plan-b-T10.md"]
    want = (INTRO + EMPTY + "## 0.3.0\n\n### From an older plan\n\n- Kept.\n\n### A one\n\n- One.\n\n"
            "### B two\n\n- Two.\n\n"
            "### B ten\n\n- Ten.\n\n" + OLD)
    assert (skill / "CHANGELOG.md").read_text() == want
    assert left(skill) == ["README.md"]
    assert package.release(skill) == []  # again: nothing moves, nothing doubles
    assert (skill / "CHANGELOG.md").read_text() == want


def test_the_release_works_with_no_unreleased_section(tmp_path):
    skill = skill_folder(tmp_path, log=INTRO + OLD, plan_a_T1="### A one\n\n- One.\n")
    package.release(skill)
    assert (skill / "CHANGELOG.md").read_text() == INTRO + EMPTY + "## 0.3.0\n\n### A one\n\n- One.\n\n" + OLD


def test_the_release_leaves_an_empty_unreleased_heading_that_the_next_release_takes_again(tmp_path):
    skill = skill_folder(tmp_path, plan_a_T1="### A one\n\n- One.\n")
    package.release(skill)
    first = (skill / "CHANGELOG.md").read_text()
    assert first.startswith(INTRO + EMPTY + "## 0.3.0\n\n### From an older plan")
    # An older plan's task writes under the heading again; a new entry file comes in; the next release.
    (skill / "CHANGELOG.md").write_text(first.replace(EMPTY, "## Unreleased\n\n### Later, older plan\n\n- Late.\n\n"))
    (skill / "changelog.d" / "plan-c-T1.md").write_text("### C one\n\n- C.\n")
    (skill / "VERSION").write_text("0.4.0\n")
    assert package.release(skill) == ["plan-c-T1.md"]
    log = (skill / "CHANGELOG.md").read_text()
    assert log == (INTRO + EMPTY + "## 0.4.0\n\n### Later, older plan\n\n- Late.\n\n### C one\n\n- C.\n\n"
                   + first[len(INTRO + EMPTY):])
    assert log.count("## Unreleased") == 1 and all(log.count(h) == 1 for h in ("### A one", "### C one", "### Late"))
    assert package.release(skill) == [] and (skill / "CHANGELOG.md").read_text() == log  # again: no change


def test_a_release_stopped_while_removing_the_files_is_finished_with_nothing_lost_or_repeated(tmp_path, monkeypatch):
    skill = skill_folder(tmp_path, plan_a_T1="### A one\n\n- One.\n", plan_a_T2="### A two\n\n- Two.\n")
    real, gone = Path.unlink, []

    def stop_after_one(self, *a, **kw):
        if gone:
            raise KeyboardInterrupt  # the run stops here: CHANGELOG.md written, one file removed
        gone.append(self.name)
        return real(self, *a, **kw)
    monkeypatch.setattr(Path, "unlink", stop_after_one)
    with pytest.raises(KeyboardInterrupt):
        package.release(skill)
    monkeypatch.setattr(Path, "unlink", real)
    log = (skill / "CHANGELOG.md").read_text()
    assert gone == ["plan-a-T1.md"] and left(skill) == ["README.md", "plan-a-T2.md"]
    assert package.release(skill) == ["plan-a-T2.md"]
    assert (skill / "CHANGELOG.md").read_text() == log and left(skill) == ["README.md"]
    assert log.startswith(INTRO + EMPTY + "## 0.3.0\n") and log.count("## Unreleased") == 1
    assert log.count("### A one") == log.count("### A two") == log.count("### From an older plan") == 1


def test_a_release_that_stopped_before_removing_the_files_is_finished(tmp_path):
    entry = "### A one\n\n- One.\n"
    skill = skill_folder(tmp_path, plan_a_T1=entry)
    package.release(skill)
    log = (skill / "CHANGELOG.md").read_text()
    (skill / "changelog.d" / "plan-a-T1.md").write_text(entry)  # as if it was never removed
    assert package.release(skill) == ["plan-a-T1.md"]
    assert (skill / "CHANGELOG.md").read_text() == log and left(skill) == ["README.md"]


@pytest.mark.parametrize("kw, problem", [
    ({"version": "0.2.0", "plan_a_T1": "### A\n"}, "already has a section for 0.2.0"),
    ({"version": "0.2.0"}, "already has a section for 0.2.0"),
    ({"notes": "### A\n"}, "not named"),
    ({"plan_a_T1": "- no heading\n"}, "must start with"),
    ({"plan_a_T1": "### A\n\n## 0.9.0\n"}, "must start with"),
    ({"log": INTRO + OLD}, "nothing to release"),
    ({"log": INTRO + EMPTY + OLD}, "nothing to release"),
    ({"log": INTRO + EMPTY + OLD, "version": "0.2.0", "plan_a_T1": "### A\n"}, "already has a section for 0.2.0"),
])
def test_a_release_that_would_lose_or_misplace_an_entry_changes_nothing(tmp_path, kw, problem):
    skill = skill_folder(tmp_path, **kw)
    before = (skill / "CHANGELOG.md").read_text(), left(skill)
    with pytest.raises(package.PackageError, match=problem):
        package.release(skill)
    assert ((skill / "CHANGELOG.md").read_text(), left(skill)) == before


def test_two_prs_that_each_add_an_entry_file_never_conflict(tmp_path):
    skill = skill_folder(tmp_path)

    def git(*args):
        out = subprocess.run(["git", "-c", "user.name=Example", "-c", "user.email=example@users.noreply.github.com",
                              "-c", "commit.gpgsign=false", "-C", str(skill), *args], capture_output=True, text=True)
        assert out.returncode == 0, out.stdout + out.stderr
    git("init", "-q", "-b", "base")
    git("add", "-A")
    git("commit", "-qm", "base")
    for name in ("plan-a-T1", "plan-a-T2"):
        git("checkout", "-qb", name, "base")
        (skill / "changelog.d" / f"{name}.md").write_text(f"### {name}\n\n- Changed.\n")
        git("add", "-A")
        git("commit", "-qm", name)
    git("checkout", "-q", "base")
    for name in ("plan-a-T1", "plan-a-T2"):
        git("merge", "-q", "--no-ff", "-m", f"merge {name}", name)
    assert package.release(skill) == ["plan-a-T1.md", "plan-a-T2.md"]
    log = (skill / "CHANGELOG.md").read_text()
    assert log.count("### plan-a-T1") == log.count("### plan-a-T2") == log.count("### From an older plan") == 1


def test_the_repos_own_entries_are_well_named_and_stay_out_of_the_package(built):
    _, skill = built
    assert (package.SKILL_SRC / "changelog.d" / "README.md").is_file()
    package.entry_files()  # raises on a file with another name
    assert not (skill / "changelog.d").exists()
