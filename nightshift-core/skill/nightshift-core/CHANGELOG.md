# Changelog

Versions of the nightshift-core skill. A major version changes only with a format change that old records can't follow; `config check-hash` stops a project whose `nightshift.yaml` names another major version.

## Unreleased

### A task store with a local database (plan beads v1)

- A second task store adapter, `beads` (adapters/task_store/beads/), keeps each factory's tasks in a local database and saves them to `factories/<name>/task-store/` in project files (`services.task_store: {adapter: beads, home: project_files, confirm: ...}`), or pushes a copy to a private repo (`home: repo`). Every write is a journal entry first, then a saved generation; no file there is ever changed, every read names the generation it read, and a write counts as confirmed only once a second session has read its save back (docs/adapters.md, "A store with a local database").
- `tasks start` restores the newest good save in a fresh local database, applies the writes of its own line that reached the journal, and lists every other unsaved write as a conflict, never applied and never dropped. A lead replaced while it writes is refused, and an older or broken copy is skipped and flagged.
- Every `tasks` command goes through the chosen store, and `tasks from-plan`, `tasks migrate --to STORE` (dry run and real), the end-of-factory close, the steward's `task-stores`, single-writer and plans-store checks, the lead's status and the validator work with it. `bd init` writes no agent files.
- An end-to-end test from the release zip runs a lead that writes and dies before its save, and a replacement lead under a raised number that restores and carries on while the orchestrator reads the view, and a `tasks from-plan` stopped after two of its three writes that ends with all three, each once, when run again.
- Left to check: test 5, the repo home on a real private repo, with a writer killed right after a write.
- Known limits, not fixed here (the next follow-up plan): a factory whose lead has already ended can't have its tasks closed on this store; a failed push to a repo home isn't retried or counted yet; `tasks migrate` decides what the store holds from one listing before its start, and a second listing after the start comes before any factory is switched to this store.

### Core follow-ups (plan core-follow-ups v1)

- The card plan approval gate runs in the core's `tasks from-plan` path before any task store adapter is called, so every task store gets it, including one with no gate of its own. The core and every task store read the task table with one reader, `nslib.plans.read_task_table`.
- The route word `coordinator` is refused for every role kind that runs in a thread of its own (lead, worker, reviewer, validator, steward). It stays allowed for the orchestrator and for a role with no kind yet. `announce due` and `announce list` skip an agents.json entry with a bad thread value and report it under `bad_thread`, instead of failing for the whole audience.
- The schemas describe fields the code already writes: the steward report's `since`, `to_confirm` and `confirmed` (approval event ids only), and a setup step's optional machine `check` (exactly one of `path_exists` or `config_set`). `ledger list` shows an announcement event's `action` and announcement id.
- `ns.py plan graph --plan PATH [--write] [--base REF]` writes a plan's Graph section from its task table: waves by `depends` and shared `touches`, who runs each task (a subagent for size S, a worker for larger), and the integration line after a wave of parallel build tasks. `--write` refuses a frozen `v<N>/` copy, and, with `--base`, a plan already on the base branch. It no longer exits 9, and the plan template points to it.
- Merge commits an agent makes, base merges included, carry both trailers (nightshift-core/CLAUDE.md and the development type's coder role). docs/genericity-check.md lists checkpoint.md's credit link as the one outside link kept.

### Work stages and releases (plan status-generators v1)

- `ns.py flow` writes `status/flow.json`. It holds the eight work stages (in, triage, queue, plan, build, review, waiting on the owner, live), for all factories and for each one. Each stage has its count, oldest wait, blocked count, limit, 7-day median, finished in the last 24 hours and a state. The file also names the bottleneck. Each stage is counted from the record its owner already writes, and task stages come from the leads' status.json and run record timelines, so the numbers are the same with any task store. Blocked is a flag that counts in the task's stage, never a stage of its own. The limits are the effective `stage_wait_limits`, and a factory's own value wins.
- `ns.py releases` writes `status/releases.json`: the releases of the last 48 hours, newest first. A release is a done effect whose registry entry has a `release_kind` and whose done evidence shows one, such as a merge whose evidence holds its `deploy`, so a merge that didn't deploy isn't listed. Each release has a P-number (`number give P`), which it keeps across rebuilds and which is never reused. Each entry also gives its check state, its undo, and its host's limits when it went through a host.
- Only the orchestrator runs either command. `status rebuild` runs both before `page.json`, writes each file only when its content changed, and lists the P-numbers it gave. Neither command exits 9 any more. An end-to-end test from the release zip merges two PRs, one that deployed and one that didn't, and checks that the merges show in both files before and after the reviewer's check.

### Report schedules, goal reasons and ending fixes (plan core-follow-ups-2 v1)

- The daily report and weekly review schedules are listed in `status/schedules.json` only after an applied change switched them on. An applied change records the steward schedule keys it switched on as `schedules_on`, inside the hash the owner approves. Init switches on all three, and a later change that sets a time switches on that one. A time already in nightshift.yaml, or a new skill version, never adds a schedule by itself. After `/factory remove` they stay listed but off until a later init. The steward's schedule check uses the same list.
- `report shown NUMBER [--day D]`: any role can check, read-only, whether an R- or P-number was shown in a day's reports (later reports of the day and that week's review included). The orchestrator's deadline step uses it instead of a library call.
- Goal readings may carry `reason` and `fix` (short strings) in a lead's status and in run records, and the weekly review prints them. A lead fills both when a goal is off track and reports a goal's value in the unit of its target. Plan rows may carry `since`, the time the plan was opened, and the flow measures a plan's wait from it.
- Ending a factory closes each task its end block marks `close` through the task store's `close` operation, for any store, before the folder is archived. The files store takes `tasks close --end-change ID` from the orchestrator, only for a task that change marks close once the change is being applied. A second `/factory init` is refused (exit 3) while another init change waits. `/factory remove` raises each setup to-do to undo once, even when two factories share the step.

### The content factory type (plan content-type v1)

- A second factory type, `content` (S12), in `types/content/`. It plans, drafts and checks posts and emails from a calendar: the lead plans the week on a card, writers draft, a post-checker on another model checks, and the owner publishes and sends by hand. It has no repo and no code host. Its places are connectors and the calendar, and its plans live in project files and are approved on a card. It needs the `task_store` and `calendar` services. Which drive, design tool and calendar provider it uses are settings, never special cases.
- Two effect types of its own, `publish_post` and `send_email`, both done by the owner (`executor.who: [owner]`), so no agent posts or sends. `send_email` can never be made auto. Its principle pack adds C1 to C5: only the approved package goes out, the owner publishes and sends, every claim has a source, voice and audience come from the context docs, and every planned item is on the calendar. Three role files add to the core's generic roles: `content-lead`, `writer` and `post-checker`.
- The genericity sketch of a content factory (`types/_sketches/content.yaml`) is gone: its checks in tests/sketches now run against the real type. An end-to-end test runs a content factory's week from the release zip: an intake item, a card plan, calendar entries, a draft, the owner's publish recorded with `effect done-by-owner`, and the post-checker's check. It also checks that a writer can't write the calendar and that no agent can publish.

### Card taps, settled approval flags, check results, odd size cells and strict decisions files (plan core-follow-ups-4 v1)

- Approval and answer events with a card source record the tapped option word for word (`option`). `ledger append` exits 2 when a card source has no option, or when another source has one. The steward checks the recorded option against the card: the card is the owner's card for that request, lists the option, and the option approves. It lists these events under `confirmed_on_record`, apart from `confirmed`, because the tap itself is the orchestrator's word (decision D1).
- A steward flag can name the approval or answer events it covers (`events`; any other id exits 2). Named events leave `to_confirm` and are `followed` through the flag's request, so they are never flagged again as still unconfirmed:
  - the owner's answer lists them under `settled` in one report, and then they are dropped;
  - a withdrawal that joins another request moves them to that request;
  - an expiry or any other withdrawal puts them back in `to_confirm` with a flag.
  Silence never settles one (decision D2). roles/steward.md lists the four check results: `pass`, `flag`, `skipped` and `error`.
- `beyond_envelope` asks the owner about any plan task whose size cell isn't exactly S, M or L, with or without `largest_plan`, so a task store that doesn't check sizes can't create such a task unapproved (decision D3).
- decisions.md is read strictly: one `# Decisions` title. A "none" line passes only as exactly `None`, `None open` or `None yet`, with or without a full stop. Anything else outside a decision makes the file unreadable, and `no_product_decision` fails closed on it (decision D4).

### Approval rules (plan approval-rules v3)

- A standing approval rule, `rules/AR-<n>.md`, lets the orchestrator approve a class of small, similar plans that are approved on a card, without a card each time. A rule never approves an effect, a merge or a change. A rule names the factories it covers and its conditions: the largest task size, the paths the tasks may touch, no new effect types, inside the factory's envelope, and trusted input. It also needs a fresh reviewer on a different model, and it has a sample size and an expiry date. Five exclusions are always checked, whatever the rule says: the request is for a plan, the plan holds no product decision, it changes no policy, its input is trusted, and it stays inside the envelope.
- A rule is the owner's. It comes into force only when a change the owner approved is applied, and `change apply` writes its `added` or `changed` ledger event. Lifting a suspension, or bringing back a revoked rule, is a change the owner approves too.
- `ns.py rule check --rule AR-n --request ID` prints each condition with pass or fail and one line of evidence. Each reviewer records its own verdict on the frozen plan as a `review` ledger event, so the fresh-reviewer condition is checked from those events, not from the lead's word.
- An approval under a rule (`approved_by: AR-n`) is accepted only from the orchestrator, for a plan, while `rule check` passes. It lists every condition's result. Every Nth one is marked `sampled`, and the orchestrator raises a review request to the owner for it. `tasks from-plan` accepts such an approval when the rule was active at its time.
- `rule suspend` stops a rule at once on a bad outcome: a failed check on one of its plans' effects, more than 2 review rounds on a task, a rollback, or the owner overturning a sampled approval. `rule revoke` stops it at once on the owner's own card or message. After either, the rule's plans go to the owner on a card. The steward's `rules` check finds an approval under a rule that wasn't in force, a bad outcome on a rule still active, and a sampled approval with no request.
- The orchestrator, reply, steward and reviewer role texts say when each step happens. An end-to-end test from the release zip covers adding a rule, two approvals under it with one sampled, a failed check that suspends it, the next plan going to the owner, and a revoke.
### The relay and uptime checks (plan relay v1)

- The relay is one small, always-on place for outside events, such as a site going down or a production deploy. It checks each sender's shared secret, keeps one key per outage, drops repeats except one "still down" every 5 minutes, and closes the key when the site recovers or after 24 hours. It keeps only ids, fixed values and times, never free text. Agents read it through three routes, `health`, `keys` and `uptime`, each with its own route token. The host routes are reserved and answer "not built". The contract is in docs/adapters.md, "relay", and names no platform.
- `relay/core.js` holds all of the relay's logic with no dependencies. relay/SHIM.md lists the six things a platform must give it: requests in and out, a store with read-after-write and compare-and-set on one key, a clock, a timer, secrets, and a probe for the checks. The platform is chosen later, and nothing is deployed in this version.
- The first uptime adapter, `builtin`, runs its checks inside the relay on its 5-minute timer. Two failed checks open a key, and two passes close it. Because the relay can't tell the owner when it is down itself, a factory that takes alerts gets a setup to-do for an outside watcher, and one for the relay's route-table row.
- `ns.py relay health` and `ns.py relay keys [--open]` read the relay with the role's route token, which is never printed or stored. When the orchestrator runs them, they fill the relay's line in status/tools.json. They never follow a redirect, so the token only ever goes to the relay's own address. The validator checks nightshift.yaml's `relay` block and every route a role is granted.
- An end-to-end test from the release zip runs the relay locally. Its built-in checks see a site go down, stay down and recover, and a role reads the key through `ns.py relay keys`.

### Learning every day: lessons and doc edits (plan learning v1)

- A lesson is a new file in `lessons/inbox/`, written with `ns.py lesson add` by a lead, the orchestrator or the steward. It names its origin: an owner's correction, a rejected approval, a review finding, an incident or a decision. It also names its trust, and it is refused when the origin doesn't fit. Workers pass theirs to their lead. Lessons from outside text or another model are kept, but they never become an edit.
- Before the daily report, the steward runs `lessons draft`. It checks that each lesson's origin exists, and it drops untrusted lessons, one-offs and duplicates. Then it drafts exact edits to docs that already exist, one place each, preferring to reword or merge a rule over adding one. It proposes retiring a rule unseen for 90 days, flags two rules that conflict, and counts sightings in `lessons/seen.json`, never in the docs. Each draft gets an L-number.
- The daily report ends with up to 5 edits, each with its exact old and new text, and never cuts them. An edit unanswered for 7 days is dropped and listed in the weekly review. It comes back when its lesson is seen again, and a rejected edit comes back only with a new origin.
- The owner types `accept L-n`, `reject L-n` or `L-n: <new wording>`, and the orchestrator records it with `lessons answer`, citing the owner's message. Then the doc's owner runs `lessons apply` on a reference doc in project files. It writes the edit only when the accepted text's hash matches and the old text is still there, copies the approved doc to the ledger as a `doc-applied` event, and moves its `verified_against`. On a mismatch it marks the edit for redraft and writes nothing.
- An edit to a repo doc is a docs-only PR that the owner merges. An edit to principles.md or a policy doc goes on a card as a change. Ending a factory withdraws its pending edits. The role texts say who does each step.
- An end-to-end test from the release zip covers:
  - an edit accepted and applied, then a correction to it applied the same way;
  - a rejected edit that writes nothing;
  - a rule changed by hand, which is redrafted;
  - the end of the factory withdrawing its pending edits.

### Outages: triage, incidents and the alert path (plan incidents v1)

- The relay calls the alert task once for each new outage, each still-down repeat and the weekly test alert. Each call carries only fixed fields: ids, kinds, times and whether it is a test. The relay counts its own calls against `triage.at_once` and the task's limit. Over a limit, it records the call as refused and keeps the outage open, and the next repeat tries again. Overlapping outages take turns, so a second one is never stuck behind the first.
- The alert session turns those fields into one line, such as `triage: example-site urgent example-site:inc-4471 down since 2026-12-31T03:11:00Z`, and sends it to the orchestrator by message, or posts it in the project chat if that is all it has. Its own prompt carries the steps and the line format, so it needs no project files. `ns.py triage line` writes the line, and `triage take` reads it back and refuses anything else. `triage take` files one intake event per outage and says whom to wake: the area's standing lead for an urgent line, the queue for the rest, and nobody for a paused factory.
- The orchestrator reminds itself after 2 minutes, with the first still-down repeat as the fallback. It replaces a lead that hasn't taken the outage, and tells the owner if the new lead doesn't take it either.
- The lead keeps one incident file per outage, `factories/<name>/incidents/<key>.md`, with `ns.py incident open`, `add` and `close`. Opening it records the intake item as taken. While it is open, the lead adds still-down repeats and logs, by reference only. Closing names the outcome: recovered, rolled back or fixed by a PR.
- The steward's `incidents` check flags an outage no lead took and an incident left open after its outage ended. With no relay set up, it only compares incidents with intake items. `status rebuild` shows the alert lines taken today, those not yet taken, and the last test alert's result in `status/tools.json`.
- An end-to-end test from the release zip covers:
  - the local relay seeing a site go down, with an alert session that has only its prompt;
  - the hand-over to the standing lead, with a still-down repeat reaching the same lead and incident;
  - a second outage getting its own alert, and both incidents closed on recovered;
  - the weekly test alert posted in the chat and logged as a test.

## 0.2.0

Stage 2 items finished since 0.1.0, packaged from one commit of the nightshift-core branch. Parts of later plans already merged are listed too; commands they don't build yet still exit 9.

### Calendars (plan calendar v1)

- A new service role, `calendar`, for any kind of calendar (content, releases, reviews), with five operations: `list`, `get`, `add`, `update` and `cancel`. An entry has a title, a start and an optional end (a date, or a timestamp with its offset), a status (`planned`, `confirmed`, `done` or `cancelled`), the tasks, intake items or requests it belongs to, notes, and who changed it last. Nothing is ever deleted: cancelling sets the status and keeps the entry. A manifest says where the calendar lives, whether people outside the project see it (`shared`), whether it keeps time offsets as given, and how it is reached. Formats in docs/adapters.md, "calendar", `schemas/adapters/calendar.schema.json` and `schemas/records/calendar-entry.json`.
- The first adapter, `files`, keeps one record file per entry in project files, under `factories/<factory>/calendars/<calendar folder>/<yyyy-mm>/`. A calendar belongs to the factory whose scope names it, so two factories that use the same name have two calendars in the adapter. For now `config validate` still refuses that config, because its area-overlap rule treats both areas as naming the same calendar place. The folder is the name lowercased, with each run of other characters turned into one hyphen ("Content calendar" becomes `content-calendar`), and `config validate` refuses two names in one factory that give the same folder. `list` reads only the months it needs. Moving an entry to another month is refused: cancel it and add a new one, so no file moves or goes away.
- `ns.py calendar list|get|add|update|cancel --factory F --tool NAME`: agents use any calendar through the same commands. It refuses (exit 3) a calendar outside the factory's scope, any role of another factory, a write by anyone but the lead of the area whose scope holds the calendar, and every write to a calendar whose adapter is `shared: true`, until a later plan adds the effect type the owner approves for those writes. Any role of the factory can read. Commands in docs/cli.md, "calendar".

### The steward's full duties (plan steward-full v3)

- Four more daily checks (S11): `stale-docs` (a context doc whose `watch` changed after its `verified_against`), `handovers` (a hand-off no lead took in time), `tool-grants` (a tool used without its role's grant) and `plans-store` (a plan task missing from the task store, or a store task no plan explains). Each flag becomes an `ask-orchestrator` request like the others, and a check that can't run is a flag, never silence.
- `audit build`: every `steward run` rebuilds `AUDIT.md` from run records and the ledger, one section per factory (ended ones included), listing an unreadable file as unreadable. It is never written by hand, and nothing is moved or deleted to build it.
- Moving to auto: per factory and action, the steward counts verified effects in a row. An undo (`undoes: <effect id>` in its key fields), a failed, unverifiable or pending check, a demotion or a declined proposal resets the count. At `auto_after` (default 10 in 30 days) it writes one `propose auto` request per streak, never for a `never_auto` action. The orchestrator raises it as a `/factory` change card, and only the owner's approval moves the action.
- Work proposals: TODO and FIXME lines in the factory's repos, checks failed in the last day and goals off track become intake items of kind `proposal`, each naming its source and trust. A duplicate by content is not filed, there are at most `proposals_per_week` (default 5), and a proposal a lead rejects never returns.
- `cleanups`: branches and draft PRs older than 14 days that no open task names, listed in one request per run, never the default or base branches (decision D3). The orchestrator raises one owner to-do with the command to delete each by hand. No agent and no command deletes them (decision D1).
- The weekly review adds "What keeps going wrong" (steward and review findings on 3 or more days, each once), "Actions proposed for auto" (approved, declined or open) and "Cleanups" (done or open). "Rules that keep being broken" now lists only rules suspended or revoked.
- The code host interface gains four read-only operations, `list_branches`, `list_drafts`, `search_code` and `commits_by_path`, implemented in the first adapter. The role texts describe each duty once: roles/steward.md, roles/orchestrator.md and roles/lead.md.

### Page publishing and short-lived agents' deadlines (plan core-follow-ups-3 v1)

- `status publish --artifact ID [--replace]`: the orchestrator records the control page's artifact id with a command instead of editing `status/page.json` by hand. It sets `published.artifact`, `recorded_at` and `replaced` (the id it replaced, or null), keeps every other field, refuses any other role, and refuses a second, different id unless `--replace` is given, since the page is always republished to the same artifact. `status rebuild` keeps all three fields. The command publishes nothing.
- `agents set --deadline ISO`: the orchestrator stores a worker's, reviewer's or validator's brief deadline, and a later `agents set` without the flag keeps it. A lead, steward or orchestrator with one exits 2, as their limit is fixed. The control page's silence limit for such an agent is now the time from its `started_at` to its deadline, so a silent short-lived thread becomes a health problem. Without a deadline the limit stays null and `status rebuild` names the agent in its notes. Existing calls and records without the flag keep working.

### Asking another model (plan other-model v1)

- `ask-model` (S9): a lead asks another company's model one question through an `other_model` tool. It ships off: nothing in the core grants it, and granting it to a lead, adding a provider, storing its key as a network secret and setting its spending cap are the owner's steps, each through a change the owner approves. Only a lead whose role holds the tool calls it, itself or through a subagent under its own run; workers, reviewers, helpers and the orchestrator never do. Its first use is an extra review before the reviewer starts, whose findings reach the reviewer as data and never count as a round (roles/lead.md, "Asking another model").
- Before anything is sent, the prompt must pass `secrets scan` and quote no ledger event, run record or checkpoint. Each call is an `other_model_request` effect, under the owner's approval of the prompt's hash or an auto action the owner grants with the tool. The run record logs exactly what was sent, the adapter, the answer and the intent's id, and the answer is data. An adapter error reports `blocked: tool:<name>:<kind>` and leaves the intent open for `effect recover`.
- The first adapter, for one provider, is in its own folder under `adapters/other_model/`. Its key is a network secret that the adapter never reads or sends, and the model name is an option, not a constant.

### Control page (plan control-page v1)

- A control page (S6) shows the project on one screen, often a phone: a status line (an open incident first, then setup incomplete, then health problems, else running normally), the top three Needs you items, each factory and the orchestrator as a block with icons, and a Latest feed. Health and the daily report open as side panels, and each factory opens its own page with stage tiles, agents and goals. It reads `nightshift/` live as the viewer, makes no outside request, holds no controls, and shows "unknown", never "ok", for a file it can't read. Its buttons only copy chat commands.
- `status rebuild` writes `status/page.json` last, with counts, orders and inputs but never a state that depends on the clock. The page decides each block's state, the health problems and the status line when it is viewed, so a lead that went silent after the rebuild still shows as silent. Fields in docs/formats.md, "Control page data".
- `show <id>` in chat brings an item back: R- and P-numbers, an agent, a task, an incident, a report or `/factory <name> status`. An open request's card goes up again; anything else is posted. Nothing is approved from the page or from `show` (replies.md).
- The release zip carries `control-page/` with its four sample days, and `--check` refuses a zip without the page. The orchestrator publishes it as a private artifact once a version holding it is approved and in use; the owner allows it once, and later versions republish the same artifact (roles/orchestrator.md, "The control page").

### Daily report and weekly review (plan daily-report v1)

- `report daily` (S5): the steward writes one report a day to `reports/<date>.md` from records already written, and the orchestrator posts it as written. It has seven parts in order: Needs you (every open request, numbered, with its card or command, never cut); Done since the last report; At risk or blocked (including a merge with no matching approval); Bottleneck; Goals, off track first, judged by each goal's own target; Next; and a Health line with each factory's status age, the steward's last run and one Also line. Outside Needs you it keeps to 15 lines and counts what it cuts. A quiet day is one line, and a source that can't be read shows "unknown". A rerun the same day writes `<date>-2.md` and never overwrites (decision D2).
- `report weekly`: `reviews/<yyyy-Www>.md` opens with every open "whenever" request, then each goal against its target with the lead's reason and fix, expired and parked work, and rules suspended or revoked plus steward findings repeated on 3 or more days. An empty week is one line.
- `shown` in both lists the numbers put in front of the owner; the deadline step reads it in every report and review, reruns included. Records in docs/formats.md, "Daily report and weekly review"; commands in docs/cli.md, "report".

### Ending a factory and removing nightshift (plan factory-end v1)

- `/factory <name> end` is a change like a pause (S3). The proposal records an end block on the card: every open task and the factory it goes to (or closed), the requests to withdraw, the pending checks the orchestrator takes over, the schedules and tool grants to switch off, outside to-dos for the owner, the docs to archive or hand to a role, and the announcements and agents to end. Applying it runs those steps in order, each safe to repeat (`change resume` finishes a stopped one), writes `final-report.md` and moves the folder to `archive/<name>-<date>/`. The validator refuses an end that leaves another factory's task waiting on what this one provides.
- Temporary factories: `factory end-check NAME` says whether the definition's `ends_when` (a date, a goal's target, or all tasks done) is met, with evidence. The lead runs it at the start of each run and reports when it is met. The proposal runs it again itself, and an end whose condition is met applies at once as a tightening; any other end waits for the owner's card. The steward flags a condition that has been met for more than a day with no end change proposed.
- `/factory remove` is one project change on one card: an end for every factory, every schedule switched off, the steward ended, and to-dos to undo the setup steps outside. `nightshift/` and the ledger stay as the record, and every schedule stays off until a later `/factory init` starts over.

### Announcements and freezes (plan announcements v2)

- Announcements (S1): the orchestrator tells every agent, one factory or one role something for up to 30 days with `announce send`, and ends one early with `announce end`. Every agent reads and acks the ones for it at the start of each run (one ack file per thread). Urgent ones are resent after 15 minutes unacked, then flagged; the steward reports an urgent one still unacked after its resend, a chain renewed more than twice, and one for a factory that no longer exists. A parent agent puts the active ones into its subagents' prompts. Rules in actions.md, "announce"; records in docs/formats.md, "Announcements".
- Freezes: an announcement's `holds` names effect types that may not start while it is active. `effect intent` refuses a held one with error `frozen` and records nothing; extra key fields play no part, and nothing else exempts an effect. `status rebuild` marks a waiting approval that a freeze holds `held_by_freeze`.

### Fixes from switching nightshift on (plan switch-on-fixes v1)

Gaps found when 0.1.0 was first switched on in a project, each fixed where the rule lives:

- Approvals: a reply without an R-number counts only when exactly one approval is open and the owner's meaning is clear; it is recorded for that request's exact hash and echoed, and the orchestrator asks in every other case. A typed approval with a number still needs the hash characters, and principles and policy docs are still approved only on a card (replies.md; the steward cites it). An approval is read by its id and author, never taken for a thread's brief (gaps 1, 5).
- The steward keeps `confirmed` in its report, writes the last ledger event it covered as `last_event`, and puts its report id in `pointers` (gaps 2, 4).
- Scheduled tasks: a platform that creates a task switched on, or starts it a few minutes late, is expected; when the orchestrator can't create or switch scheduled tasks, the role's own thread does it and reports the ids (commands/factory.md; gaps 3, 7).
- A role's `thread` may be the route word `coordinator`, for a role reached by the coordinator route (the orchestrator); `agents set --thread coordinator`, schedule runs and answers use it (gap 6).
- ns.py is always `scripts/ns.py` next to the SKILL.md that was read; the account-skill search is one way to find it (gap 8a).
- Setup to-dos may carry a machine check (`path_exists`, `config_set`); `setup todos` reports `check_passed` with its output, and the orchestrator withdraws a to-do whose check passes instead of answering it, raising it again if the check fails later (gap 8b).
- The development lead checks `git check-ignore` before writing the plan home or CLAUDE.md and force-adds such files, and uses the host's branch when the host fixes it (gaps 9, 10).

### Plans approved on a card (plan card-plans v1)

- Plans whose home is project files (S4, `plan_home: {where: project_files, path: "factories/{factory}/plans/{slug}/", approved_by: card}`): the factory's lead drafts in that folder and runs `plan freeze`, which checks the task table, copies design.md, work-plan.md and decisions.md into a `v<N>/` folder that is never rewritten, and prints the hashes of design.md and work-plan.md for the request's `hashes`. decisions.md is copied but not hashed, so a decision logged while the card waits doesn't void it.
- `plan check`: before the orchestrator writes the approval for a plan card, it hashes the frozen files again; if one changed, the approval is void, nothing is written, and it asks again with the current hashes (replies.md, "Recording a reply").
- The validator refuses `approved_by: card` outside project files or outside `factories/{factory}/plans/`.
- The approval gate (decision D2): `tasks from-plan` takes a card plan only from its frozen `v<N>/work-plan.md`, through any task store adapter. When the plan needs approval (the factory isn't automatic, the plan goes beyond the factory's envelope, or a request asks for it) it refuses the plan until an owner's approval event matches the frozen files' hashes; a plan that may start without approval needs none.

## 0.1.0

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
