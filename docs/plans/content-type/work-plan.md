---
plan: content-type
version: 1
---

# S12 Content factory type: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). A coder thread may take more than one task in turn.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Write the content type, its registry and principles | build | nightshift-core/types/content/type.yaml; nightshift-core/types/content/registry.yaml; nightshift-core/types/content/principles.md; nightshift-core/tests/types/content/test_content_type.py | | acceptance check 1 has passing tests; suite passes | M |
| T2 | Write the content type's three roles | doc | nightshift-core/types/content/roles/content-lead.md; nightshift-core/types/content/roles/writer.md; nightshift-core/types/content/roles/post-checker.md; nightshift-core/tests/types/content/test_content_roles.py | T1 | acceptance check 2; role tests pass | S |
| T3 | Retire the content sketch | build | nightshift-core/types/_sketches/content.yaml; nightshift-core/tests/sketches/test_sketches.py; nightshift-core/tests/sketches/sketch_support.py | T1 | acceptance check 3; suite passes | S |
| T4 | Cover a content factory's week end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_content.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T2; T3 | acceptance checks 4 and 5; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1, after calendar T2 (the `calendar` role and its files adapter, which check 1 uses).
- Wave 2, in parallel: T2 and T3; they touch different files.
- Wave 3: T4, after T2, T3 and calendar T2; the integration step, its review covers S12 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 4 | 2 | 8h |
