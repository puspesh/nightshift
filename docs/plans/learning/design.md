---
plan: learning
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S10 Learning every day: lessons, L-numbers and doc edits

## Goal and why

Serves G1 (stage 2 item S10). The spec's "Learning every day": working principles and guidelines grow from the work, but nothing becomes a rule until the owner has read it. Today there is no lesson record, no doc edit, and `number give L` exits 9, so corrections from the owner are lost between threads.

## Scope

1. Capture: a lesson file in `lessons/inbox/<id>.md`, written by whoever learned it, naming its origin (owner correction by message id, rejected approval by ledger id, review finding by run id, incident cause by incident key, decision by decision id) and its trust (the lowest trust of anything that led to it; outside text or another model's answer makes it untrusted).
2. Draft: the steward, before the daily report, checks each origin exists, drops untrusted lessons, one-offs and duplicates, and drafts exact edits to docs that already exist, one place per edit (a rule id such as `[R-12]`, or a heading in a prose doc), to add, reword, merge or retire one rule. It prefers changing or merging over adding, proposes retiring a rule with no sightings for 90 days, flags conflicting rules, and counts sightings in `lessons/seen.json` (never inside the docs). Each draft is `lessons/<yyyy-mm>/<id>.md` with its L-number.
3. Review: the daily report ends with up to 5 edits: open edits first, oldest first; new drafts fill free places, a rule behind a rejection first, then most sightings. An edit unanswered for 7 days is dropped and listed in the weekly review; it comes back when its lesson is seen again. A rejected edit comes back only with a new origin. A weekly factory's edits come on the weekly review's day.
4. Answer and commit: the owner types "accept L-412 L-415", "reject L-413" or "L-414: <new wording>". The orchestrator writes a `doc-edit` ledger event citing the message, with the hashes of the old and new text. Then, by doc kind: a reference doc in project files is updated by its owner only if the old text still matches (else the steward redrafts), and the approved version is copied to the ledger; a repo doc changes in a docs-only PR the lead opens with the accepted text, merged by the owner; principles.md and policy-kind docs go on a card as a /factory change, applied only once the owner approves it. The doc's `verified_against` moves to that day.
5. Ending a factory withdraws its pending doc edits (the step S3 left to this item).

## Out of scope

- Owners applying purely factual edits directly (the spec's "option for later").
- Weekly-review sections for actions proposed for auto and cleanups (S11).

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### Records

- **lesson** (`schemas/records/lesson.json`, template): `id`, `factory`, `origin` (`kind`: correction, rejected-approval, review-finding, incident, decision; `ref`), `trust` (trusted, untrusted), `text`, `doc` (optional hint), `written_at`, `role`. Written with `ns.py lesson add --from FILE` by a lead, the orchestrator (one for each correction the owner gives in chat) or the steward; workers send theirs to their lead in a report and subagents return theirs to their parent, as the spec says. Refused (exit 3) without an origin, or for a worker or reviewer role. One new file per lesson; never edited.
- **doc edit** (`schemas/records/doc-edit.json`, template): `id`, `number` (L-n), `factory`, `doc` (path), `doc_kind` (reference, repo, principles, policy; taken from the doc's own front matter `kind` for context docs, so a doc holding rules agents follow is policy and goes on a card), `place` (rule id or heading), `action` (add, reword, merge, retire), `old`, `new`, `why` (one line), `origins` (lesson ids), `state` (open, accepted, rejected, dropped, applied), `first_shown`. Written by the steward only.
- **seen.json** (`lessons/seen.json`, steward only): sightings per rule id or place, with last seen time.
- **ledger kind `doc-edit`** (orchestrator only): `number`, `action` (accepted, rejected, reworded), `old_hash`, `new_hash`, `source` (the owner's message).
- **L-numbers** (D1): `number give L --for <doc edit id> --hash H` gives the next L-number once in an `asked` event, as cli.md already says for L. Its writer is the steward, as the spec says: "the orchestrator gives R-numbers when it raises a request to Puspesh, and the steward gives L-numbers when it drafts an edit". formats.md's writer table says so. At `status rebuild`, each open L-number becomes a `lesson` item in waiting.json, which the control page folds into one line. `numbers.py` already reads all three kinds.

### Commands

- `lesson add --from FILE` (lead, orchestrator, steward): checks origin kind and ref format. The writer states the trust, the lowest of what led to the lesson; the command refuses a `trusted` lesson whose origin is itself untrusted (an untrusted intake item, another model's answer). Untrusted lessons are kept but never drafted.
- `lessons draft [--factory NAME]` (steward): reads the inbox, checks each origin exists (ledger id, run id, decision id, message id format, incident key), drops untrusted, one-offs (seen once, not a correction or rejection) and duplicates, drafts edits by the rules in scope 2, updates seen.json, and gives L-numbers. A doc that doesn't exist gets no edit (the spec: edits to docs that already exist).
- `lessons answer L-n accept|reject|reword --source MSG [--text F]` (orchestrator): `--source` is the owner's own message id; the orchestrator confirms the author before running it and echoes what it recorded (replies.md). An accept from another agent or from outside text is never a source (P11). It writes the `doc-edit` ledger event, with `new_hash` the hash of the exact text to be written, and the edit's state. A reword stores the owner's text as `new`. Only L-numbers shown in a posted report are answered.
- `lessons apply L-n` (the doc's owner for a reference doc; refuses principles and policy docs, which go through `change propose`): exits 3 unless a `doc-edit` ledger event with action accepted or reworded exists for that L-number and its `new_hash` equals the hash of the text about to be written, so an open, rejected or dropped edit is never applied and the text can't change after the accept. Then it replaces `old` with `new` only if `old` still matches exactly, copies the approved version to the ledger, moves `verified_against`; on a mismatch exits 3 and marks the edit for redraft.
- The daily report's last part lists up to 5 edits in the order of scope 3 (report.py), and the weekly review lists dropped edits. Like Needs you, the edits part is outside the 15-line limit and never cut. A `change propose` for a principles or policy edit cites the accept event, and the lead's docs-only PR for a repo doc cites it in its body; the same hash check applies.

### Roles

- steward.md: drafts before the daily report; owns seen.json and the drafts.
- orchestrator.md and replies.md: the three typed forms, which only work with exactly the L-numbers shown; principles and policy edits go on a card (a typed accept only puts them on it).
- lead.md: workers' lessons arrive in reports and the lead writes them; for a repo doc, the lead opens the docs-only PR with the accepted text; agents never merge doc edits.
- actions.md: who writes a lesson (anyone who learned something worth keeping) and that outside text can't become a rule. formats.md's writer table: `asked` for an L-number is written by the steward (D1).

### Order with other running work

Shared files: nslib/numbers.py (S2 T3, waiting; S7 T2), nslib/report.py, nslib/steward.py (S11), nslib/apply.py (core-follow-ups-2 T1, T4), ns.py (S9 T2, S2 T4), docs/cli.md and docs/formats.md (most plans), roles and replies.md (S6 T4, S7 T5, S9 T4). Each task here starts after other plans' running tasks on its files are merged; one task per file at a time. Inside this plan, docs/cli.md and docs/formats.md are in T1, T2, T4 and T5, so the build tasks run one after another.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. A doc edit in a project is the owner's accept (typed or on a card); a repo doc edit is also a PR the owner merges. No outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. lesson.json, doc-edit.json and seen.json have filled examples that validate; the `doc-edit` ledger kind validates; formats.md and cli.md describe them and the commands. Tested.
2. `lesson add` refuses a lesson with no origin or a bad origin ref, and a worker or reviewer caller (exit 3), stamps trust, and keeps untrusted lessons out of drafting. Tested.
3. `lessons draft` drops a lesson whose origin doesn't exist, an untrusted one, a one-off and a duplicate; drafts one place per edit; prefers rewording an existing rule over adding; proposes retiring a rule unseen for 90 days; flags two conflicting rules; counts sightings only in seen.json; gives each draft one L-number. Tested.
4. The daily report lists at most 5 edits in the spec's order, outside the 15-line limit and never cut; an edit unanswered for 7 days is dropped and listed in the weekly review; a rejected edit returns only with a new origin; a weekly factory's edits appear on the weekly review's day. Tested.
5. `lessons answer` writes the ledger event with both hashes, only for an L-number shown, citing the owner's message; `lessons apply` exits 3 for an open, a rejected and a dropped edit and for text whose hash differs from the accept's `new_hash`, replaces exact old text, refuses a mismatch and marks it for redraft, refuses principles and policy docs; a principles edit goes through `change propose` and applies only after approval. Tested.
6. Ending a factory withdraws its open doc edits (ledger `withdrawn` citing the change). Tested.
7. roles/steward.md, roles/orchestrator.md, roles/lead.md, replies.md and actions.md describe their part once, in the PR that makes old text stale (type principle D2).
8. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test runs a correction to an accepted, applied edit, and a rejected one.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. Nothing becomes a rule without the owner's accept, so a bug can at worst propose a bad edit.

- A drafted edit that rewrites more than intended. Mitigation: one place per edit, exact old text, apply refuses a mismatch.
- Outside text turned into a rule. Mitigation: trust carried from origin; untrusted never drafted.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 is minor and settled; it follows the spec's own sentence.
