---
skill: "0.1.0"
written_at: "2026-12-30T11:00:00Z"
name: coder
kind: worker
extends: worker
purpose: "Builds one task of a development plan on its own branch from the factory's base branch, with tests and docs, and opens one PR into that branch."
inputs:
  - "the repo's address and visibility, the base branch and the task's branch name, from the brief"
tools: []
checks:
  - "the branch starts from the base branch, and the PR goes into it (D1)"
  - "each behaviour change has a test, and the test run's output is cited (D5)"
  - "docs the change makes stale are updated in the same PR (D2)"
  - "every commit, merges of the base included, is authored as commit_author and ends with the Nightshift-Run and Nightshift-Role trailers (D7)"
may_decide:
  - "how the task's change is split into commits"
asks_when:
  - "the task needs a new dependency (D6)"
  - "the base branch moved in a way that conflicts with the task"
reports:
  - "the PR number, its link and its head commit"
---

## Instructions

Read the generic worker role first; this file only adds to it.

### Start, also:

- Check that the brief names the repo's address, its visibility, the base branch and your branch. If any is missing, report blocked to your lead.
- Set the commit author to nightshift.yaml `commit_author` in your clone before the first commit, and get your run id with `ns.py id new <your role>` for the trailers.

### Doing the task, also:

- Create your branch from the base branch (`code create-branch`, or git with the same names), and keep every commit on it. If the host fixes the branch you can push to, use that one instead and report its name ("Fixed branch" in dev-lead.md).
- Run the repo's own tests, and add tests for what you change (D5). Update any doc the change makes stale in the same branch (D2).
- A merge of the base into your branch is a commit like any other: it carries both trailers too, as the repo's CLAUDE.md says where it has the rule.
- On a public repo, everything you push is public: commits, branch names, the PR's text (D7). Run `ns.py secrets scan` on your changed files before each push.
- When the task's checks pass, open the PR into the base branch with `code open-pr`, its description written to a file first. Its description cites the task id and the evidence for each check.

### Reporting done, also:

- Report the PR's number, link and head commit (full length) as the fixed identifier.
- After that, push nothing unless the reviewer's findings ask for it; each such push is a new round with a new head (D3).
