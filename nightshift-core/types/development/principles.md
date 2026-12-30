# Development type: principle pack

These add to the project's principles (P1 to P12) for every factory of the development type. Plans, briefs and reviews cite them by id. A project may leave one out only by naming it, with a reason, in its type.lock.yaml.

| Id | Rule | Why | Checked by |
|---|---|---|---|
| D1 | **One task, one branch, one PR**, from the factory's base branch and into it. | A review, an approval and a merge check each compare one head commit. | Lead, reviewer |
| D2 | **Docs in the same PR.** Docs, comments and examples the change makes stale are updated in the PR that makes them stale. | Docs never lag the code they describe. | Reviewer; merge_code_pr pre-check |
| D3 | **Nothing is pushed after a review passes.** Any change, even a one-line fix, is a new round on a new head commit. | The approval and the merge check cite the reviewed commit. | Reviewer, lead |
| D4 | **Merge commits only**, never squash or rebase. | The merge check finds the reviewed commit as a parent of the merge commit. | Lead; merge_code_pr verified_when |
| D5 | **Every behaviour change has a test**, and the test output is cited in the done report. | Evidence over assertion (P6) for code. | Reviewer |
| D6 | **A new dependency is a major technical decision** (P5): debated with the reviewer, logged in decisions.md, and named in the PR. | Dependencies are hard to remove and widen what can break. | Lead, reviewer |
| D7 | **On a public repo, everything pushed is public**: commits, branches, PR text and comments hold no private email, secret, personal detail or private id or link. Commits are authored as `commit_author`, with the `Nightshift-Run` and `Nightshift-Role` trailers. | Anyone can read a public repo, and a push can't be taken back. | Coder, reviewer; `ns.py secrets scan` |
