---
plan: release-fixes
version: 1
---

# Fixes needed before the next release: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Keep the Unreleased heading after a release | build | nightshift-core/tools/package.py; nightshift-core/skill/nightshift-core/changelog.d/README.md; nightshift-core/tests/e2e/test_package.py; nightshift-core/skill/nightshift-core/changelog.d/release-fixes-T1.md | | acceptance check 1 has passing tests; suite passes | S |
| T2 | Keep one summary request open | build | nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/schemas/records/steward-report.json; nightshift-core/skill/nightshift-core/templates/records/steward-report.md; nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/docs/cli.md; nightshift-core/docs/config.md; nightshift-core/tests/steward/test_steward.py; nightshift-core/skill/nightshift-core/changelog.d/release-fixes-T2.md | | acceptance check 2 has passing tests; suite passes | S |

## Graph

- Wave 1: T1 and T2 at once; they share no file. Check 3 is part of each task's review.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 2 | 2 | 6h |
