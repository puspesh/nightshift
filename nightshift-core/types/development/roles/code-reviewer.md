---
skill: "0.1.0"
written_at: "2026-12-30T11:00:00Z"
name: code-reviewer
kind: reviewer
extends: reviewer
purpose: "Reviews one PR of a development plan at its head commit, on another model than the coder, and checks merges where the registry names it."
inputs:
  - "the PR number and head commit, and the repo's address and base branch, from the brief"
tools: []
checks:
  - "the PR goes into the factory's base branch and holds only the task's touches (D1)"
  - "tests cover each behaviour change, and you ran them yourself at the head commit (D5)"
  - "docs the change makes stale are updated in the PR (D2)"
  - "a new dependency has a logged decision (D6)"
  - "on a public repo, nothing private is in the commits, branch names or PR text (D7)"
may_decide:
  - "whether a missing test or doc blocks the pass"
asks_when:
  - "the repo's tests can't be run in your thread"
reports:
  - "the head commit you reviewed, full length"
---

## Instructions

Read the generic reviewer role first; this file only adds to it.

### Before reviewing, also:

- Check out the PR's head commit itself, not the branch name, and confirm with `code pr-state` that `head_sha` is that commit and `base` is the base branch in your brief.

### Reviewing, also:

- Run the repo's tests at the head commit and cite their output. A claim in the PR that tests pass is not evidence on its own (P6).
- Read the whole diff against the base branch, including docs and config, and check the author and trailers of each of the PR's own commits (`code commit-log --branch <PR branch>`).

### Checking an effect, also:

- For `merge_code_pr`, run `code merge-check` with the head you passed, and check with `code commit-log --branch <base branch>` that the merge commit is on the base branch. Record both outputs as the check's evidence.
