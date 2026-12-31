---
plan: core-follow-ups-4
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Core follow-ups 4: card taps, settled approval flags, check results, odd size cells and loose decisions files

## Goal and why

Serves G1. Five gaps found while using nightshift. The steward's first full run found three, and the reviewers of PR 128's and PR 150's third rounds found one each. None is in an approved plan, so this plan collects them for the owner.

1. **Card taps can't be read.** An approval or answer whose source is a card goes to the steward's `to_confirm`. The steward then reads the card by its id, but the platform tools return the card's question and options, not the option the owner tapped. So a card source can never be confirmed. Only the orchestrator sees the tap, in the wake that carries it.
2. **A flagged approval never leaves `to_confirm`.** `steward run --from` takes `confirmed` and `flags`, but an approval the steward flagged in step 1 isn't confirmed, so `carry_unconfirmed` lists it again on every run and adds a "still unconfirmed" flag each time. Nothing says how a flag the owner has dealt with is closed. The first run's 81 standing-rule merge approvals (request steward-20261230T233533Z-jxxw) are the live case.
3. **Check results aren't listed.** A check result must be `pass`, `flag`, `skipped` or `error` (steward.py `load_own` and schemas/records/steward-report.json), but roles/steward.md never lists the values or says when each is used.
4. **An odd size cell passes the envelope gate.** In `plans.beyond_envelope`, a size cell that isn't exactly `S`, `M` or `L` (`XL`, `l`, `**L**`, `L (big)` or empty) is not counted as over `largest_plan`, although the function's docstring says an unreadable cell counts as beyond. The files task store refuses such a table itself, so nothing gets past today. A task store that doesn't check sizes would create the tasks with no approval in an automatic factory.
5. **A decisions file can hide text.** `rules._decision_blocks` (approval-rules, PR 150) accepts any line that starts with "None", whatever follows it, and any number of top-level `#` headings before the first decision. `None, except the price goes up 20%` or a `# D1: price goes up` title then passes, and `no_product_decision` reports "0 decisions". No rule is in force yet: this must be fixed before the first approval rule is switched on.

## Scope

- Approval and answer events with a card source record the tapped option. The steward checks the card against it (D1).
- The steward's findings name the approval events each flag covers. Those events leave `to_confirm` and are followed through the flag's request until the owner answers it, then listed as settled once. Silence never settles one (D2).
- roles/steward.md lists the four check results.
- `beyond_envelope` counts any size cell that isn't S, M or L as beyond the envelope (D3).
- `rules._decision_blocks` reads decisions.md strictly: one `#` title, and "None" only as a whole line (D4).
- The CHANGELOG entry.

## Out of scope

- The steward's flag itself: R-10 (change orchestrator-20261230T235625Z-ga7q) settles merge approvals from now on. This plan only adds the way an answered flag is closed. The owner's answer to request steward-20261230T233533Z-jxxw is the owner's, recorded by the orchestrator as for any request.
- Reading a tap from the platform. No platform tool returns it today. If one appears, the steward can use it as a second check (D1).

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### Card taps (T1)

- schemas/records/ledger-event.json: approval and answer events gain an optional `option`, the label of the card option the owner tapped, copied word for word from the card.
- `ledger append approval|answer` with a `card:<id>` source and no `--set option=...` exits 2. Message and pr sources take no option (exit 2 with one). Events written before T1 have none, and the steward treats them as today.
- roles/orchestrator.md: when a wake carries a card choice, write the option's label into the event.
- roles/steward.md step 1, for a card source: read the card by its id. It must exist, be the owner's card for that request (or plan or change) and no other, and list the event's `option` among its options. For an approval, that option must approve. For an answer, the option is the answer, so the steward checks only that it is listed and that the card asks that request's question. An event with a card source and no `option` stays as today: read, and flag it if it can't be confirmed. Known limit, stated once in steward.md: the tap itself is the orchestrator's word. The steward checks that the recorded option exists, approves and fits the request, not that the owner tapped it (D1).
- The report shows that limit on every run: a card-sourced event the steward passes on its recorded option is listed under `confirmed_on_record`, apart from `confirmed` (confirmed from the source itself). The steward's findings file has both lists, and schemas/records/steward-report.json, the report body and docs/formats.md name both.
- docs/formats.md (ledger events) describes `option` once, and docs/cli.md's `ledger append` entry gives the two new exit-2 cases.

### Settled approval flags (T2)

- The steward's findings file (roles/steward.md step 3): each flag may name `events`, the approval event ids it covers. `steward run --from` checks that each one is an approval or answer event in the ledger (exit 2 if not).
- An event named by a flag leaves `to_confirm`. It is carried in `steward/latest.json` and the report under `followed`, as `{event, request}`, where `request` is the flag's request (new, or the open one it joined). It isn't flagged again as "still unconfirmed".
- On each run, for each `followed` entry, by its request's ledger events:
  - `answer` (the owner's, replies.md): the entry moves to `settled`, listed in that run's report with the answer's event id, then dropped.
  - `withdrawn` with reason `joins <request id>` (actions.md, "Duplicates"): the entry follows the request it joined, and is carried.
  - `expired`, or any other `withdrawn`: the entry goes back to `to_confirm` and is flagged again ("approval <id> was never settled"). Nothing is ever approved by silence (actions.md).
  - none of these: it is carried. The request stays the one place that holds the outcome: what the owner decided is in its answer (D2).
- schemas/records/steward-report.json gains `followed` and `settled`. The weekly review and the daily report don't change.
- roles/steward.md step 1 and step 3: an approval that fails is a flag that names its event. The same finding on a later run joins the open request (as today) and names its events too. docs/formats.md (steward report) and docs/cli.md (`steward run`) say so once.
- **The 81 older approvals.** The steward's next run names them on its flag of check `approvals` (what: "Approvals cite a standing owner message, not an approval of that exact request"), which joins request steward-20261230T233533Z-jxxw. They leave `to_confirm` and are followed. When the owner answers that request and the orchestrator records the answer, they are listed as settled once.

### Check results (T2)

roles/steward.md lists the four results once: `pass` (ran and found nothing), `flag` (ran and raised at least one flag), `skipped` (couldn't run for a stated, expected reason, such as an adapter without the capability), `error` (failed to run; it is also a flag, line 87). The schema and `load_own` already accept exactly these.

### Odd size cells (T3)

`plans.beyond_envelope`: any row whose size cell, stripped of spaces, isn't exactly one of `S`, `M`, `L` adds "task <id> has size <cell>, which isn't S, M or L". This holds when the factory has no `largest_plan` too, because a plan that doesn't show it fits asks the owner (the docstring's rule). A test runs the gate with the test suite's fake task store, which doesn't check sizes, on the five cells above and on an empty one. Each must ask the owner, and no task may be created.

### Strict decisions files (T5)

`rules._decision_blocks`, outside a decision block:

- exactly one top-level `#` heading, the title, before the first decision; a second `#` heading anywhere is unreadable;
- a "none" line is accepted only when it is exactly `None`, `None.`, `None open`, `None open.`, `None yet` or `None yet.` (the last two are in tests/rules/test_rules.py today); a line that starts with "None" and goes on is unreadable;
- any other free text outside a decision is unreadable, as today.

Unreadable means what it means today in that function: the file fails closed, so a rule that needs `no_product_decision` doesn't apply and the merge waits for the owner. docs/formats.md (decisions.md) states the two limits once. The reviewer's cases are the tests: `None, except ...`, `None open, but ...`, a `# D1: ...` title followed by a second `#` heading, and two `#` headings before the first decision.

### Order with other running work

- T1 changes nslib/ledger.py, schemas/records/ledger-event.json and docs/formats.md, which PR 150 (approval-rules T2, merged as 83e3d4d3) also changed. T1 starts from the base with PR 150 in.
- T2 changes nslib/steward.py, roles/steward.md, docs/cli.md and docs/formats.md, which PR 145 (core-follow-ups-2 T1) also changes. T2 starts after PR 145 merges, and after T1 and T5 (steward.md, formats.md).
- T5 changes nslib/rules.py, which PR 150 added, and docs/formats.md. It starts after T1 (formats.md). It must merge before S7 T3, which lets `change apply` write the first rule event, so S7 T3's brief waits for it.
- T3 shares no file with them and can start at once.

## Effects

Each task's code PR is `merge_code_pr`. Under R-10 it merges on the auto rule once this plan is approved, on the head the reviewer passed. The plan is approved by the owner. The new fields are written only to project files (ledger/, steward/): no outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `ledger append approval|answer` with a card source needs `option` and refuses it for other sources; the steward confirms a card-sourced event only when the card lists that option, the option approves (for an approval), and the card is for that request, and lists it under `confirmed_on_record`, apart from `confirmed`; an event without `option` is handled as before; docs/cli.md gives the new exits. Tested.
2. A flag in `--from` with `events` takes those events out of `to_confirm` and carries them as `followed` with the flag's request; once that request has the owner's `answer` they are listed under `settled` in one report and then dropped; a `withdrawn ... joins <id>` moves them to the joined request; `expired` or another withdrawal puts them back in `to_confirm` with a flag; an event id that isn't an approval or answer exits 2. Tested, including a run that joins an open request.
3. roles/steward.md lists the four check results with their meaning, and describes `option`, `events`, `followed` and `settled`, each once; docs/formats.md and docs/cli.md match (type principle D2).
4. `beyond_envelope` asks the owner for any size cell that isn't exactly S, M or L, with or without `largest_plan`; with the fake task store no task is created for any of the six cells. Tested.
5. decisions.md with a second `#` heading, a `#` title before the decisions that isn't the only one, or a line that starts with "None" and goes on is unreadable, and `no_product_decision` fails closed on it; exactly `None`, `None.`, `None open` and `None yet` (with or without the full stop) still pass, so tests/rules/test_rules.py is unchanged. Tested with the reviewer's cases.
6. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The project runs on 0.1.0 until a new version is approved.

- Approval events written before T1 have no `option`. Mitigation: the field is optional for them, and the steward handles them as today.
- A `followed` entry whose request is never answered is carried for ever. Mitigation: it stays visible in every report, and when the request expires, the events go back to `to_confirm` and are flagged again, so the owner is asked again rather than the approvals dropping out.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 to D4 are minor and settled; the owner's approval of this plan confirms them.
