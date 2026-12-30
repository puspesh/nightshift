"""context/INDEX.md (T13): every context doc in one generated list, from the docs' front matter."""
import pytest

from steward_support import ctx

from nslib import Refused, UsageError, index


def doc(root, rel, fields=None, body="Text.\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    fm = "".join(f"{k}: {v}\n" for k, v in (fields or {}).items())
    p.write_text(f"---\n{fm}---\n{body}" if fields is not None else body)


FULL = {"owner": "dev-lead", "kind": "reference", "read_by": "[dev-*, website-*]",
        "verified_against": '"3f9c2e1 (2026-12-29)"'}


def test_index_lists_project_and_factory_docs(project):
    doc(project, "context/glossary.md", {**FULL, "owner": "orchestrator", "read_by": "['*']"})
    doc(project, "factories/dev/context/deployment.md", {**FULL, "where": '"app:docs/DEPLOYMENT.md"'})
    out = index.cli(["build"], ctx(project))
    text = (project / "context" / "INDEX.md").read_text()
    assert out["path"] == "context/INDEX.md" and out["docs"] == 2 and out["written"]
    assert text.index("## Project") < text.index("glossary") < text.index("## Factory dev") < text.index("deployment")
    assert "| deployment | `app:docs/DEPLOYMENT.md` | dev-lead | reference | dev-*, website-* | 3f9c2e1 (2026-12-29) |" in text
    assert "Docs missing index fields" not in text


def test_index_names_docs_missing_fields_and_unreadable_ones(project):
    doc(project, "context/answers.md")  # no front matter at all
    doc(project, "context/broken.md", body="---\nowner: [unclosed\n---\n")
    index.build(ctx(project))
    text = (project / "context" / "INDEX.md").read_text()
    assert "- `context/answers.md`: no owner, kind, read_by, verified_against" in text
    assert "- `context/broken.md`: unreadable" in text


def test_index_rewrites_only_on_change_and_skips_itself(project):
    doc(project, "context/glossary.md", FULL)
    first = index.build(ctx(project))
    again = index.build(ctx(project, now="2026-12-31T07:00:00Z"))
    assert again["written"] is False and again["hash"] == first["hash"] and again["docs"] == 1


def test_only_the_steward_builds_the_index(project):
    with pytest.raises(Refused):
        index.cli(["build"], ctx(project, role="orchestrator"))
    with pytest.raises(UsageError):
        index.cli(["rebuild"], ctx(project))
