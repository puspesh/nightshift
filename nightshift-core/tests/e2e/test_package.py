"""The packaged skill: valid for upload as a claude.ai skill, complete, and runnable on its own."""

import subprocess
import sys
import zipfile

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
