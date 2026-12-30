# Changelog

Versions of the nightshift-core skill. A major version changes only with a format change that old records can't follow; `config check-hash` stops a project whose `nightshift.yaml` names another major version.

## 0.1.0 (release candidate)

The core, built by hand before nightshift builds the rest of itself.

- The orchestrator's wake routine, routing, replies with R-numbers and cards, and lead replacement.
- `/factory init`, `new`, changes in words, `pause`, `resume`, `all pause`, `status`, `update type`, `show`, all through one change path: propose, validate, classify (tighten or loosen), approve, apply, resume.
- Records and the ledger: requests, changes, intake, run records, tasks, checkpoints, steward reports; one file per ledger event; R-numbers rebuilt from the ledger; status files rebuilt from records.
- The eight standard actions, and the generic effect steps behind "act": intent with pre-check, done, check by another agent, recovery after a crash.
- Generic lead, worker, reviewer, steward and validator roles, and the plan format.
- The steward's daily core checks and `context/INDEX.md`.
- Adapters: task files (task store) and GitHub (code host).
- One factory type: development.

Not in this version (stage 2): announcements, the daily report and weekly review, the control page, approval rules, other task stores and hosts, other-model tools, incidents and alerts, and the content and website types. Their commands exit 9.
