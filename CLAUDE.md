# CLAUDE.md

Rules for Claude sessions working in this repo. Work on the nightshift core has its own rules in [nightshift-core/CLAUDE.md](nightshift-core/CLAUDE.md).

<!-- nightshift:checkpoint start. Added by the development factory's setup PR; change it only through a new version of the type's template. -->
## Nightshift: keeping context

Nightshift agents that work in this repo for days (a factory's lead) keep a checkpoint outside the repo, in the project's nightshift files at `agents/<role>/state.md`. When a conversation in this repo is summarized or compacted:

- Keep the checkpoint's opening block word for word: the goal, scope and done-when check, what to verify first, what it is waiting on, and the owner's corrections.
- Keep every id, path, hash, branch name, PR number and commit exactly as written. Never shorten or paraphrase them.
- Keep the pointers (plans, requests, run records, decisions, ledger events) by id. Their content may go; their ids may not.
- Mark any result not yet seen as unresolved. Never fill it with a guess.
- After a summary, re-read the checkpoint and the files it points to before acting. Files win where they disagree with the summary.
<!-- nightshift:checkpoint end -->
