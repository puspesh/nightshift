# Changelog

Versions of the nightshift-core skill. A major version changes only with a format change that old records can't follow; `config check-hash` stops a project whose `nightshift.yaml` names another major version.

## Unreleased

### Fixes from switching nightshift on (plan switch-on-fixes v1)

Gaps found when 0.1.0 was first switched on in a project, each fixed where the rule lives:

- Approvals: a reply without an R-number counts only when exactly one approval is open and the owner's meaning is clear; it is recorded for that request's exact hash and echoed, and the orchestrator asks in every other case. A typed approval with a number still needs the hash characters, and principles and policy docs are still approved only on a card (replies.md; the steward cites it). An approval is read by its id and author, never taken for a thread's brief (gaps 1, 5).
- The steward keeps `confirmed` in its report, writes the last ledger event it covered as `last_event`, and puts its report id in `pointers` (gaps 2, 4).
- Scheduled tasks: a platform that creates a task switched on, or starts it a few minutes late, is expected; when the orchestrator can't create or switch scheduled tasks, the role's own thread does it and reports the ids (commands/factory.md; gaps 3, 7).
- A role's `thread` may be the route word `coordinator`, for a role reached by the coordinator route (the orchestrator); `agents set --thread coordinator`, schedule runs and answers use it (gap 6).
- ns.py is always `scripts/ns.py` next to the SKILL.md that was read; the account-skill search is one way to find it (gap 8a).
- Setup to-dos may carry a machine check (`path_exists`, `config_set`); `setup todos` reports `check_passed` with its output, and the orchestrator withdraws a to-do whose check passes instead of answering it, raising it again if the check fails later (gap 8b).
- The development lead checks `git check-ignore` before writing the plan home or CLAUDE.md and force-adds such files, and uses the host's branch when the host fixes it (gaps 9, 10).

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
