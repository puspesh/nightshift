---
plan: control-page
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S6 Control page

## Goal and why

Serves G1. S6 is in wave 2B and depends on S2 (flow.json, releases.json). The spec's control page is the one place the owner looks, often on a phone: a status line, the top three Needs you items, each factory as a block with icons, and a Latest feed, with everything else one tap away. It reads nightshift/ live as the viewer; controls stay in chat. Today the status files it needs mostly exist (status.json, waiting.json, agents.json, schedules.json, tools.json), but no page exists, the counts it shows are worked out nowhere, and `show <id>` is not a command.

## Scope

- `status/page.json`: one generated file that holds every count and order the page shows and the inputs for every time-dependent state, so each count has one source (D1). States that depend on the clock are decided by the page at view time.
- The page itself: static files in the repo, reading `status/page.json` and the other status files through the artifact files feature, built to the spec's layout for desktop and phone.
- `show <id>` in chat: the orchestrator puts that item's card or record up again (R-, P-, L-numbers, agent, task, incident, report, factory status).
- Publishing: the orchestrator publishes the page as a private artifact; the owner opens it once and allows file access.

## Out of scope

- Writing from the page: controls stay in chat in v1 (spec). Every button copies a command.
- Incidents (S14) and host readings (S15): the page shows them once those items write them; until then their places stay empty, never "ok".
- Doc edits (S10): folded into one Needs you line once S10 adds them.
- A real-phone test: the owner's step after publishing, recorded as a test result, not an acceptance check here.

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### page.json

`status rebuild` (the orchestrator) also writes `status/page.json` (schema `schemas/records/page.json`), from the other status files only. It holds counts, orders and inputs, never a state that depends on the clock (D1):

- `needs_you`: every waiting.json item in the spec's fixed order (blocks an incident; doable now, most work unblocked first, then oldest; held by a freeze, marked; doc edits folded into one line), each with its `kind` icon key, `short`, `since` and the copyable command. The page shows the top three and "See all".
- `blocks`: one per factory and the orchestrator, with the inputs for its state: the source file's `written_at`, the lead's `state` and `reason`, open work, the current run's deadline, `ended_at`, setup to-dos open, open incident key; its first goal reading for the ring; and the six icon counts, each from the same source as its list.
- `health_inputs`: tools and sign-ins failing (tools.json), each agent's last check-in and its limit (agents.json), threads in use and the limit, readings against their 85% lines, and the list of status files read with their `written_at` (a file that couldn't be read is listed as unreadable).
- `latest`: releases (from releases.json), changes and announcements (from the ledger), newest first.
- `freeze`: one line per announcement in force that holds effects, with its end time.

Each entry names the file it came from.

### Decided at view time

The page decides, each time it renders, from page.json's inputs and the live files' `written_at`: each block's state (running, paused, not heard from, incident, idle, unknown, ended, setup incomplete) with the spec's rules (idle turns red only past 26 hours, or with open work and a file older than the run's deadline; ended shown for 7 days); the health problems (the five kinds; incidents and failed releases are not among them) and their one count used by the header, the status line and the panel; and the status line in the spec's order (an open incident; setup incomplete; health problems; else running normally). When a live source file is newer than the copy page.json used, the page shows page.json's own age ("Updated 14 min ago"). A file that can't be read shows "unknown", never "ok". The logic is one small module of pure functions (`control-page/state.js`), tested with a fixed clock by a pytest test that runs it under the system's JavaScript runtime, reported as skipped where none is installed.

### The page

`control-page/` (index.html, app.js, style.css): no build step, no outside requests. It reads files only through the artifact files feature, as the viewer (D2: pass paths exactly as the listing gives them). It reads `archive/` too, for ended factories. It renders the project page (status line, Needs you, blocks, Latest; health and the daily report as header icons with side panels; an "Updated" age in the header). The health panel holds the problems, announcements in force with read counts from the ack files, the thread slots, the schedules and the steward's last run (steward/latest.json) and the factory page (incident and tool lines, Needs you and Latest for the factory, eight stage tiles from flow.json, agent chips, goals as bullet charts, details under ⋯). Build requirements from the spec: side panels close with Escape, a tap outside or Close, and keep focus inside while open; the browser's Back steps back one level; tap targets at least 44 px; copy buttons say "Copied" only when the copy worked, else show selectable text; a file that can't be read shows "unknown", never "ok"; light and dark follow the system.

### show

`show <id>` is a chat command for the spec's ids: `show R-88`, `show P-45`, `show agent <role>`, `show task <id>`, `show incident <key>`, `show report <date>`, and `/factory <name> status`. The orchestrator reads the record and puts its card up again (an open request), or posts the record (anything else). L-numbers (lessons) are added by S10 with the lessons they name. Nothing is approved from the page or from `show`. Written once in replies.md (the command table), cited from orchestrator.md.

### Publishing

The orchestrator publishes `control-page/` as a private artifact once the code is merged and the new skill version is approved, and gives the owner the link; the owner opens it and presses "Allow" once (stage-2 table). A later version republishes the same artifact. For a new project, /factory init's apply step publishes the page the same way once this version is in use, and the owner allows it once. The artifact's id is kept in `status/page.json` `published` so the page can show its own version.

### Order with other running work

Shared files: nslib/status.py (S2 T4), docs/cli.md and docs/formats.md (most plans), roles/orchestrator.md and replies.md (S2 T4, S3 T4, S5 T4, S7 T5). Each task here on one of those files starts after the other plans' running tasks on that file are merged, and branches from the base after them; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. Publishing the page creates a private artifact only the owner sees; it is done after the skill version with the page is approved, and the owner's "Allow" is theirs.

## Acceptance checks

Frozen for version 1 (P7).

1. `schemas/records/page.json` has a filled example that validates; docs/formats.md describes page.json; docs/cli.md says `status rebuild` writes it.
2. `status rebuild` writes page.json with the Needs you order fixed as above (incident first, freeze-held after doable, doc edits folded), the inputs each block and the health list need, and icon counts equal to their lists' counts; it holds no clock-dependent state. Tested.
3. The page's state module, with a fixed clock: the status line follows the spec's order (one test per case); each block state follows its rule (one test per state, including idle past 26 hours, open work past the deadline, ended after 7 days, and unknown for an unreadable file); the health list holds exactly the five kinds, and a lead silent since the last rebuild shows as a problem; page.json's age shows when a source is newer. Tested.
4. The page makes no outside request (checked by a test that scans its files for URLs and network calls), reads files only through the files feature, and shows "unknown" for a file it can't read. A headless-browser test (reported as skipped where no browser is installed; the reviewer runs it with one) loads the page with a sample nightshift/ folder for each of the spec's four sample days and checks the status line, Needs you and blocks; Escape closes a panel and focus stays inside an open one.
5. replies.md has `show` in its command table with each id kind, and orchestrator.md says how the page is published and republished, written once.
6. Generic: no vendor, tool or factory name in the page, page.json or rules; `secrets scan` and the genericity check pass.
7. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test runs a day's records through `status rebuild` and checks page.json against the page's sample day.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The page writes nothing; unpublishing it removes it.

- A count that disagrees with its list. Mitigation: page.json computes both from one source, and a test checks each icon's count against its list.
- A stale file shown as current. Mitigation: every tile shows its age from `written_at`; unreadable files show "unknown".

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 (revised after the drift check) and D2 are minor and settled.
