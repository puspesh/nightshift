# Record formats (core)

This file says how nightshift's records are written and where each one lives. The JSON schemas in `schemas/records/` are the authority for fields; this page explains them and does not repeat every field. Each record's format follows the spec's appendix ("Appendix: formats, registry and tables", record formats and status files).

Only the records the core writes are here. Stage-2 records (lesson, doc edit, incident, daily report, weekly review, `lessons/seen.json`) are added by the stage-2 items that need them. Announcements and acks (S1) were the first of them; the work stages and releases files (S2), the daily report and weekly review, and the learning records (S10) follow, below.

## How a record is stored

- **Records are markdown files with front matter.** The fields go in a front matter block between two `---` lines at the top. Free text, such as a request's longer explanation, a ledger event's copy of approved files or a role file's instructions, goes in the body below it. Records stay plain text that a person or agent can write by hand, and `ns.py` writes them the same way.
- **Status files are JSON.** `status.json` and everything in `status/` are plain JSON objects with the same field rules.
- **Front matter uses a small YAML subset, so `ns.py` can parse it with the Python standard library.** The same subset is used for config files (see docs/config.md), so there is one parser. Allowed: `key: value` lines; scalars (strings, integers, decimals, `true`, `false`, `null`); flow lists `[a, b]`; flow maps `{key: value, key: value}`; block lists (`- item`); nested maps, including list items that are maps, indented by two spaces; and `#` comments, on their own line or after a value preceded by a space. Quote a string that contains `: `, ` #`, or starts with `[`, `{`, `-`, `#` or a digit. Not allowed: anchors, tags, multi-line strings (`|`, `>`), or a key on two lines. Anything longer goes in the body.
- **Field names are `snake_case`. Enum values are lower-case words with hyphens**, such as `done-by-owner`.

## Fields every record has

| Field | Meaning |
|---|---|
| `skill` | The core skill version that wrote the record, `major.minor.patch`. |
| `written_at` | When the file was written: ISO 8601 with seconds and an explicit offset or `Z` (`ns.py` writes UTC with `Z`). Status files use it to show their age. |
| `role` | The role that wrote the record. `ns.py` stamps it from `--role`. Required in requests and ledger events, where it is the asker or the event's writer. |
| `run` | The writer's run id, when it wrote the record during a run. Optional. |

Shared types are defined once in `schemas/records/common.json` and referenced from the other schemas:

- **id**: the writer's role, the UTC time to the second with `Z`, and four random characters from `a-z0-9`, such as `dev-lead-20261230T031207Z-k3fq` (made by `ids.py`). `ns.py` makes it, puts it in the file name and refuses to overwrite an existing file. Ids need no coordination between agents.
- **hash**: sha256 over normalized bytes, 64 lower-case hex characters (one function, in `hashing.py`). People see its first 4 characters, such as `4f2c`.
- **typed numbers**: `R-<n>` for requests and to-dos, `L-<n>` for doc edits, `P-<n>` for releases. A number is given once and never reused: an R-number in an `asked` ledger event the orchestrator writes, an L-number in an `asked` event the steward writes when it saves a draft (see "Learning"), a P-number in a `numbered` one. The number lives in that event, never in the request file or in `status/releases.json`, which only shows it.
- **task id**: `<slug>/v<N>/T<n>`, with `.n` for a split (`pricing-toggle/v2/T3.1`). The slug is lower-case letters, digits and single hyphens. Where a task id is a file name, each `/` becomes `__`: `tasks/pricing-toggle__v2__T3.1.md`.
- **role kind**: the generic role a named role is: `orchestrator`, `steward`, `validator`, `triage`, `lead`, `worker` or `reviewer`. It is stored in a field called `kind` (in `agents.json`, role files and briefs). A factory may call its lead `editor`; it is still `kind: lead`. Rules key on the role kind, never on the role's name.
- **source**: something anyone can open again to check a claim: a decision card id, a chat message id, a PR number with a commit, an earlier ledger event, a project file, or a `url` for something read outside, such as a live page or post.
- **short**: a one-line label of about 28 characters (at most 40) for lists, written by whoever writes the record.
- **owner**: the person the project belongs to. Enum values say `owner`, not a name, so the formats work for any project. The spec's event for a step the owner does by hand is `done-by-owner` here.

## Versions

- Within a major version, formats only gain fields. Every schema allows fields it doesn't list, so an older reader accepts a newer file, and a reader passes unknown fields through untouched.
- A new enum value, such as a stage-2 ledger kind (`rule`, `doc-edit`, or `announcement`, added by S1), is added by the item that needs it, in a minor version. A reader that meets a kind it doesn't know reports it and leaves the file alone.
- Removing or renaming a field, or changing its meaning, needs a new major version (a new skill name, as the spec says).

## The records

The writer column follows the spec's one-writer-per-file table. The writer's role is in the record's `role` field; in a checkpoint that is also the role it holds. A role file names the role it describes in `name`, and a brief names the agent it starts in `agent_role`. Paths are relative to the project's `nightshift/` folder.

| Record | Path | Writer | Schema |
|---|---|---|---|
| Request | `requests/<id>.md` | the agent that asks | `request.json` |
| Change | `factories/<name>/changes/<id>.md`, or `changes/<id>.md` for a project-level change | the orchestrator; the validator thread fills `validator` | `change.json` |
| Intake item (and hand-off) | `factories/<name>/intake/<id>.md` | whoever files it: the orchestrator, or the steward for proposals | `intake.json` |
| Ledger event | `ledger/<yyyy-mm>/<id>.md` | whoever the event is about (below) | `ledger-event.json` |
| Run record | `factories/<name>/runs/<yyyy-mm>/<run-id>.md` | the run's lead | `run-record.json` |
| Task file | `factories/<name>/tasks/<id>.md` (task files adapter only) | the factory's lead | `task.json` |
| Calendar entry | `factories/<factory>/calendars/<calendar folder>/<yyyy-mm>/<id>.md` (files calendar adapter only; `<yyyy-mm>` is the month of `start`). The calendar folder is the calendar's name lowercased, with each run of characters other than a-z and 0-9 turned into one hyphen and hyphens trimmed from both ends ("Content calendar" becomes `content-calendar`); two names in one factory that give the same folder are refused | the lead of the area whose scope holds the calendar | `calendar-entry.json` |
| Relay event, relay key | the relay's own store, not in `nightshift/` (below, "Relay events and keys") | the relay | `relay-event.json` |
| Checkpoint | `agents/<role>/state.md` | the agent that holds the role | `checkpoint.json` |
| Role file | `type/roles/<role>.md` in a factory type; generic roles in the core skill | the type's author | `role.json` |
| Brief | none: the opening message to an agent | the lead, or the orchestrator for a new lead | `brief.json` |
| Steward report | `steward/<date>.md`; a later run the same day writes `steward/<date>-2.md`, `-3.md` and so on, and `steward/latest.json` (same fields) is the newest | the steward | `steward-report.json` |
| Incident | `factories/<name>/incidents/<key>.md` (a `:` in the key is `+` in the file name) | the factory's lead, by `incident open`, `add` and `close` | `incident.json` |
| Factory status | `factories/<name>/status.json` (`status-<area>.json` with several areas) | that area's lead | `status.json` |
| Waiting on the owner | `status/waiting.json` | the orchestrator | `waiting.json` |
| Agents | `status/agents.json` | the orchestrator | `agents.json` |
| Schedules | `status/schedules.json` | the orchestrator | `schedules.json` |
| Tools | `status/tools.json` | the orchestrator | `tools.json` |
| Work stages | `status/flow.json` | the orchestrator (`flow`, `status rebuild`) | `flow.json` |
| Releases | `status/releases.json` | the orchestrator (`releases`, `status rebuild`) | `releases.json` |
| Control page data | `status/page.json` | the orchestrator (`status rebuild`) | `page.json` |
| Announcement | `announcements/<id>/announcement.md` | the orchestrator | `announcement.json` |
| Ack | `announcements/<id>/acks/<thread>.md` | the thread that read it | `ack.json` |
| Approval rule | `rules/AR-<n>.md` | the orchestrator, applying a change the owner approved, or recording a suspension or the owner's revoke | `rule.json` |
| Daily report | `reports/<date>.md`; a later run the same day writes `reports/<date>-2.md`, `-3.md` and so on | the steward, by `report daily` | `daily-report.json` |
| Audit | `AUDIT.md` | the steward, by `audit build` | none: generated ("The steward's proposals, audit and cleanups") |
| Weekly review | `reviews/<yyyy-Www>.md`; a later run for the same week writes `reviews/<yyyy-Www>-2.md` and so on | the steward, by `report weekly` | `weekly-review.json` |
| Lesson | `lessons/inbox/<id>.md` | a lead, the orchestrator or the steward, by `lesson add`; never a worker or reviewer | `lesson.json` |
| Doc edit | `lessons/<yyyy-mm>/<id>.md` | the steward, by `lessons draft`; `lessons answer` mirrors the owner's answer in `state` | `doc-edit.json` |
| Sightings | `lessons/seen.json` | the steward, by `lessons draft` | `seen.json` |

Notes on single records:

- **Request.** `role` is the asker (the appendix's "from role"). `kind` is one of `ask-orchestrator`, `question`, `todo`, `fyi`, `approval`. A question needs `question`; a todo needs `what` and `useful_until`; an approval needs `what`, `for` (`merge`, `plan`, `change`, `effect` or `setup`), `evidence`, `undo`, `expires_at`, and either one `hash` or a list of effect `hashes` from one plan version. `topic` lets a new request with the same factory and topic join the open one. The answer never goes in this file. The `for` values are the ones the spec's waiting list uses: `merge` is a PR waiting for the owner's merge (a code plan or code change, which counts as an approval waiting), and `setup` is a setup step of `/factory init` or `new`.
- **Change.** `class` is `tighten` or `loosen`, and `class_rule` names the fixed-list item that decided it (`unlisted` means loosen). Once approved, it must carry the validator output, and a loosening must cite its approval event. `steps` is the apply checklist, each step safe to repeat, with `done_at` filled as it goes. `schedules_on` is worked out by `change propose` from the change's own files (a value in the request is ignored) and is part of the change's hash; `change apply` works it out again and refuses (exit 3) when the field differs. It holds the steward schedule keys (`steward`, `daily_report`, `weekly_review`) the change switches on. Init switches on every key its nightshift.yaml sets; any other change, a key its nightshift.yaml sets to a time the project's nightshift.yaml didn't have. A time in the config alone never switches a schedule on, and a change whose file no longer matches its ledger event's hash switches nothing on.
- **Intake item.** `kind` is `request`, `event`, `hand-off` or `proposal`. An event adds `severity`, `incident_key` and `triaged_at`. A hand-off adds `from_factory` and `from_task`, and its `trust` is the lowest trust of the sources behind it. `fields` holds what the receiving intake needs; they are descriptions and are never run.
- **Run record.** Its lists only grow: entries are added, never edited or removed. `timeline` holds every stage change and notable step with its time. `result` stays `null` while the run is open. Its optional `reverted` list marks the lead's own earlier runs whose merges a rollback took off the live target: each entry is `{run, by}`, the earlier run's id and the rollback's `done` (or `done-by-owner`) event. A lead adds it to its current, open run once the orchestrator tells it (`record append`), never to the earlier run, whose file stays as it is, and never for another lead's run. A reader finds the mark by the earlier run's id.
- **Task file.** `stage` is `ready`, `build`, `review`, `waiting` or `done`, with `stage_since`. `blocked` is a separate flag; `waits_on` says what it waits on. A superseded task is `done` with `closed_reason: superseded by v3`.
- **Checkpoint.** It carries the holder's `lead_number`; `agents.json` gives every long-running role (kinds `lead`, `steward`, `orchestrator`) one, starting at 1, and a checkpoint write checks it. Under 4 KB, which a schema can't check, so the steward does. Pointers by id only, no copies of other files and no credentials. The files of record win where they disagree.
- **Agents.** A transitory agent (a worker, reviewer or validator) may carry `deadline`, its brief's deadline, set by `agents set --deadline`. The control page's silence limit for it is the time from its `started_at` to that deadline (page.json `health_inputs.agents[].limit`); without one the limit is null and `status rebuild` names the agent in its `notes`. A lead, steward or orchestrator never carries one: its limit is fixed.
- **Brief.** It is not stored as its own file. It uses the record form so every brief carries the same fields. A brief for a lead needs `lead_number` and `factory`; any other brief is for one task and needs `task`, `plan`, `done_when`, `touches` and `deadline`.
- **Source kind `tap`.** Each tap on a decision card is a message of its own, from the person who tapped, with its own id. Its notes carry the card's id (`decision_id`) and the option. An approval given on a card has that message as its one source, `{kind: tap, id: <the tap's message id>}`, on the command line `tap:<message id>`; the card isn't a second source, since the tap names it. Only an `approval` cites a tap. Approvals written before it cite `card` and are read as before, whatever id they hold.
- **`option`.** An `approval` whose source is a tap or a card, or an `answer` whose source is a card, carries `option`: the label of the option the owner tapped, copied word for word by the orchestrator. Message and pr sources carry none, and events written before it have none.
- **Steward report.** `summary_done`, optional, names the open summary request (topic `steward-more`) once nothing in the run is over `steward_requests_per_run`; the orchestrator withdraws it, and the next run flags it if it is still open. `proposals` lists the work proposals the run filed, `counts_per_action` each factory's streak per action, and `auto_proposals` the auto proposals it wrote; see "The steward's proposals, audit and cleanups". `since` is where the run's checks started (the last run's `run_at`, or `--since`; `null` on the first run). `to_confirm` lists the approval events whose tap, card or message source only the steward can read, each `{event, source, path}` plus `option` when the event records one; one not confirmed is carried to the next run. `confirmed` lists the approval event ids the steward read and found to approve what they say, those the run confirmed from their tap (`taps` in the findings file) included; `steward run --from` refuses an id that isn't an approval event (exit 2). `confirmed_on_record` lists the card-sourced ones carrying `option` that it passed on that recorded option, whose tap rests on the orchestrator's word (roles/steward.md, step 1); `--from` refuses such an event, or one that cites a tap, under `confirmed`, and anything else under `confirmed_on_record` (exit 2). `followed` lists the approval or answer events a flag named in its `events`, each `{event, request}` with the flag's request (new, or the open one it joined): they left `to_confirm` and are carried each run until that request closes. `settled` lists, in one report only, the followed events whose request the owner answered, each `{event, request, answer}` with the answer's event id; a `withdrawn` with reason `joins <id>` moves an entry to the joined request instead, and an `expired` or any other withdrawal puts it back in `to_confirm` with a flag (decision D2 of core-follow-ups-4: only the owner's answer settles one). Each entry of `checks` has a `result` of `pass`, `flag`, `skipped` or `error` (roles/steward.md, step 3).
- **Setup step.** A type's or adapter's `setup` step (`id`, `text`, `done_check`) may carry a `check` a script can run, exactly one of `path_exists: <path under nightshift/>` or `config_set: <key>` (a key of nightshift.yaml, or `<file>:<key>` for another YAML file under nightshift/). `setup todos` runs it (docs/cli.md); a step without one is the owner's alone.
- **status.json.** `readings` (at most 24) and `agents` are optional; `taken` records each intake item taken or rejected, which is how the Queue stage is counted. A plan row's optional `since` is when its PR or card was opened, and the Plan stage's wait is measured from it (else from the plan's earliest run record). A goal reading, here or in a run record's `goal_readings`, gives its `value` in the unit of its target and may carry `reason` and `fix` (a short line each: why it is off track, and the lead's proposed fix), which the weekly review prints.
- **Incident.** See "Incidents" below.
- **Announcement and ack.** See "Announcements" below.
- **Approval rule.** See "Approval rules" below.
- **Daily report and weekly review.** See "Daily report and weekly review" below.
- **tools.json.** The core fills `tools` only. `relay`, `triage` and `last_alert_test` are filled once those exist in stage 2.

## Ledger events

One file per event, never edited, moved or deleted. Every event has `id`, `kind`, `role` (its writer), `factory` (`null` for project-level), `source`, `hash` and `policy_hash` (the hash of the factory's effective rules in force, or of the project's for a project-level event). Each kind adds its own fields and says what its `source` and `hash` hold:

| Kind | Written by | `source` | `hash` | Adds |
|---|---|---|---|---|
| `asked` | the orchestrator, when it gives out an R-number; the steward, when it gives out an L-number (`number give L`) | the card or message that asked; for an L-number, the doc edit file | the request's approval hash, else the request file's hash; for an L-number, the doc edit's hash | `number`, `request` (for an L-number, the doc edit's id), and `card` when it went on a card |
| `approval` | the orchestrator | the owner's tap on a card (`tap`), message, or PR and merge commit; under a rule, the rule file (`rules/AR-<n>.md`) | what was approved: content, change or plan hash | `request`, `for`, `approved_by` (`owner`, or `AR-<n>` for a plan approved under a rule: then also `conditions` and `sampled`, see "Approval rules"), `hashes` when one card covers several effects; `option` with a tap or card source (above) |
| `answer` | the orchestrator | the owner's card decision or message | the answer text | `request`, `answer`; `option` with a card source (below) |
| `withdrawn`, `expired` | the orchestrator | the request file | the request file | `request`, `reason` |
| `change` | the orchestrator | the change file | the change's hash | `change`; the body holds a copy of the approved files |
| `hand-off` | the orchestrator | the sending factory's report or run record | the intake file | `intake`, `to_factory` |
| `intent` | the agent doing the effect, before the call | the PR and commit, or the file, being acted on | the content the effect will apply | `effect_type`, `effect_key`, `effect_id`, and either `approval` (the approval event's id) or `auto_policy` (the policy hash that lists the action as auto) |
| `done`, `done-by-owner` | the agent doing the effect; the orchestrator for `done-by-owner`, citing the owner's message | the result, such as the merge commit or object | the content applied | the effect fields and `evidence` |
| `not-done` | the orchestrator, citing the owner; or the agent whose search was certain (`effect recover`) | the owner's card or message, or the intent | the intent's content | the effect fields and `evidence`; closes an intent whose effect never happened, so a new intent with the same key may go ahead |
| `verified`, `failed`, `unverifiable`, `pending-check` | the checking agent | what it read, such as the live URL or deploy | what it read | the effect fields, `checker`, `evidence`; `pending-check` also `next_check_at` |
| `numbered` | the orchestrator, through `number give P` (run by `releases`) | the release's `done` or `done-by-owner` event | that event's `hash` | `number` (`P-<n>`), `effect_id` (the release's intent); one per release |
| `announcement` | the orchestrator, through `announce` | `sent` and `resent`: the announcement file; `ended`: why it ends early, such as the owner's message or the effect that lifts a freeze | the announcement file | `action` (`sent`, `resent` or `ended`), `announcement` (its id); `factory` is the audience's factory, else `null` |
| `doc-edit` | the orchestrator, through `lessons answer` | the owner's own message (`kind: message`) | the answer: the doc edit's L-number, action and new text | `number` (`L-<n>`), `action` (`accepted`, `rejected` or `reworded`), `old_hash` (of `old`, of the empty text for add), `new_hash` (of the exact text to be written: the owner's wording for `reworded`, the empty text for retire), `doc` and `place` (what the edit changes, as the owner saw it) |
| `doc-applied` | the doc's owner, through `lessons apply` only (`ledger append` refuses it) | the doc, `file:<doc>` | the new doc's hash | `number` (`L-<n>`), `edit` (the doc edit's id); the body holds the whole new doc, the approved version |
| `rule` | the orchestrator | `added`, `changed`: the change's ledger event; `suspended`: the bad outcome's evidence; `revoked`: the owner's own card or message | the rule file as written | `action` (`added`, `changed`, `suspended` or `revoked`), `rule` (`AR-<n>`); `change` (the change's id) for `added` and `changed`, `reason` for `suspended` and `revoked`; `factory` is `null` |
| `review` | a reviewer of the factory (`kind: reviewer` in `status/agents.json`, the event's `factory`), about a frozen plan it reviewed | the frozen plan folder, `file:factories/<factory>/plans/<slug>/v<N>` (filled in when left out) | the hash of the whole frozen folder (`ns.py hash --tree`: design.md, work-plan.md, decisions.md) | `plan` (`<slug>/v<N>`), `result` (`pass` or `fail`); a role's latest review of a plan and hash is the one that counts |

All steps of one effect share its `effect_id`, which is the id of its `intent` event. `source` always points to something that can be opened again: an approval cites the card's decision id, the owner's message id, or the PR number and merge commit.

## Announcements

An announcement tells every agent in an audience something for a while, and may hold effect types (a freeze). The rules for who reads, acks, sends, resends and flags are in the skill's actions.md, "announce"; this section only says how they are stored. Commands: docs/cli.md, "announce".

- **Record.** `announcements/<id>/announcement.md`, written once by the orchestrator; the folder is named by its id. `audience` is `all`, `factory:<name>` or `role:<role>`. `text` and `why` are one short paragraph each. `urgency` is `urgent` or `normal`. `expires_at` is at most 30 days after `sent_at`. `request` is the request that asked for it, or `null` when the orchestrator sends one on its own (a tool down, a registry `after` step). Optional: `holds` (effect types that may not start while it is in force, each named exactly, no patterns) and `renews` (the id of the announcement it continues). A freeze holds exactly the types it names and nothing else exempts an effect from it: an incident rollback is held only when a freeze names its type.
- **Ack.** `announcements/<id>/acks/<thread>.md`, one file per thread, written by that thread: `thread`, `role` and `read_at`, all required. The file name is the thread id from `status/agents.json`; the one role with no thread id there (the orchestrator) uses its role name. Two agents of the same role, such as two coders, write two files, and a second ack by the same thread changes nothing. Every agent acks every announcement for it, urgent or not.
- **Events.** One ledger kind, `announcement`, with `action` `sent`, `resent` or `ended` and the announcement's id (table above). The record is never edited: sending, resending and ending are only events.
- **Active** means sent, `expires_at` in the future and no `ended` event for it. An announcement is **for** an agent when its audience is `all`, the agent's factory or the agent's role, from `status/agents.json`.
- **Only inform or tighten.** An announcement never loosens a rule, changes a goal or lasts for good. `holds` is the only field a script acts on, and it can only add a refusal.

## Work stages and releases

Two status files that S5 (daily report, weekly review) and S6 (control page) read. Both are generated, never written by hand, and rewritten only when their content changed. Commands: docs/cli.md, "flow and releases".

- **`status/flow.json`.** Per stage, for all factories (`stages`, `bottleneck`) and for each (`factories.<name>`). The eight stages are the keys of `stage_wait_limits` plus `live`: `in`, `triage`, `queue`, `plan`, `build`, `review`, `waiting_on_owner`, `live`. Each stage has `count`, `oldest_wait`, `blocked`, `oldest_blocked_wait`, `limit`, `median`, `finished_24h` and `state`. Times are whole seconds, null when there is nothing to measure; `limit` comes from the effective `stage_wait_limits`, and is null for `live`. Each stage is read from the record its owner writes (intake items, the lead's status.json, run record timelines, status/waiting.json, ledger effect events); blocked is a flag counted in the stage where the item stopped, never a stage. `state` and `bottleneck` follow the field descriptions in the schema.
- **`status/releases.json`.** `releases`, newest first: each effect with a `done` or `done-by-owner` event in the last 48 hours whose type's `release_kind` isn't `none` and whose done evidence shows a release. Each entry has its P-number, the effect id, `title`, `short`, `kind`, `factory`, `done_at`, the `approval` event or `auto_policy` hash its intent cited, `check` (state from the latest check event, `waiting` until one has a result), `undo`, `limits` (only for a release through a host, from the host adapter's declared capabilities) and `incident`.
- **P-numbers.** Given once per release by `number give P` inside `releases`, recorded in a `numbered` ledger event (table above), rebuilt from the ledger like R-numbers, never reused. Only the orchestrator runs `releases`, since it writes that event.

## Control page data

`status/page.json` is what the control page reads for every count and order it shows. It is generated by `status rebuild` (the orchestrator, the only writer of `status/`), from the other status files, the leads' status files, the ledger and the announcements only, and rewritten only when its content changed. Fields: `schemas/records/page.json`. Command: docs/cli.md, "status and agents".

- **Counts and orders, never a clock-dependent state.** It holds counts, orders and the inputs for each state. The page decides, each time it is viewed, each block's state (running, paused, not heard from, incident, idle, unknown, ended, setup incomplete), the health problems and the status line, from these inputs and the files' `written_at`. So a lead that went silent after the last rebuild still shows as silent.
- **`needs_you`.** Every open item of `status/waiting.json`, in the fixed order: `incident` (it blocks an incident), then `doable` (most tasks unblocked first, then oldest), then `held` (a freeze holds it; shown "after the freeze", never as doable now), then at most one `doc_edits` line folding every doc edit (L-number) into "N doc edits in today's report". Each item has its `icon` key (`urgent` for an urgent approval: it blocks an incident, or it is an approval whose request has urgency `now`; else `question`, `todo`, `approve`, `change`, `fyi`), `short`, `since` and the `command` to copy (`show R-91`). The page shows the top three and "See all".
- **`blocks`.** One per factory, then the orchestrator's, last. A factory block holds its status file's `written_at`, the lead's `state` and `reason`, `open_work`, `run_deadline`, `ended_at`, `setup_todos_open`, its first `goal` reading for the ring (with `better`: `higher` or `lower` from its target's comparison sign in the goal definition, `null` when the target can't be read or has no direction, and then the ring makes no on-track claim), its `stuck` stage from flow.json (blocked first, else the one furthest toward its limit; the page decides near or over), and the six `icons`. Each icon carries its count and the list it opens, from one source (waiting.json items without doc edits; agents.json agents; the lead's tasks with stage `build`; its tasks with `blocked: true`; its newest release; its open incident), so a count can never disagree with its list. The orchestrator's block has one icon: threads in use against `threads_max`.
- **`health_inputs`.** Failing tools and sign-ins (tools.json), each agent's `last_seen` and silence `limit` (agents.json), threads in use and the limit, the newest readings against the 85% line, and `status_files`: every file read, with its `written_at`.
- **`latest`.** Releases (releases.json), applied changes and sent announcements (ledger), newest first. **`freeze`**: one line per announcement in force that holds effect types, with `ends_at`. **`published`**: the page's own artifact id once published, else `null`, written only by `status publish`, which also sets `recorded_at` (when it wrote the id) and `replaced` (the id a `--replace` replaced, or null); both are absent before the first publish.
- **Sources and unreadable files.** Every entry names the file it came from in `source`. A file that can't be read is listed with `readable: false` and `written_at: null`, and a block built from it has no state inputs: the page shows it as "unknown", never "ok".

## Plans approved on a card

A plan whose home is project files (`plan_home.approved_by: card`) has no merge commit to prove what was approved, so its lead freezes a copy and the card carries that copy's hashes. Commands: docs/cli.md, "plan".

- **Draft.** `factories/<factory>/plans/<slug>/design.md`, `work-plan.md` and `decisions.md`, from the plan templates. The lead edits them freely until it freezes. design.md and work-plan.md both carry `version` in their front matter, and they agree.
- **Frozen folder.** `factories/<factory>/plans/<slug>/v<N>/`, made by `plan freeze` and holding a copy of the three files as they were. It is never edited or rewritten: a changed plan is frozen again as `v<N+1>/` beside it. Tasks made from it read `v<N>/work-plan.md` and get the ids `<slug>/v<N>/T<n>`.
- **Hashes.** The request for approval is `for: plan`, with `plan: <slug>/v<N>` and `hashes` holding two entries: `{effect: design, hash: ...}` and `{effect: work-plan, hash: ...}`, the hashes of `v<N>/design.md` and `v<N>/work-plan.md`. decisions.md is not hashed, so decisions logged while the card waits don't void it.
- **Checked again.** Before writing the approval, the orchestrator runs `plan check`; if a frozen file no longer matches, the approval is void, nothing is written and it asks again with the fresh hashes.

## Ending a factory

`/factory <name> end` and `/factory remove` are changes like a pause (docs/cli.md, "factory end and remove"): the record is built when the change is proposed, the card shows it, and applying it acts on its lists and nothing else, each step safe to repeat. An ended factory is archived, never deleted. Fields: `schemas/records/change.json`, `$defs` `end` and `remove`.

- **End block** (`end`, one factory). Every field is present, as an empty list when there is nothing:
  - `factory`: the factory ended.
  - `condition_met`: for a temporary factory, the result of `factory end-check`: `met`, which `ends_when` form was checked (`date`, `goal_met` or `tasks_done`), the `evidence` (the date, the goal reading, or the open task count) and `checked_at`. `null` for a factory that isn't temporary.
  - `tasks`: every open task, each with `to`: the factory that receives it through a `provides` link, or `close`. Applying the end closes each `close` task through the task store's `close` operation, before the folder is archived.
  - `requests`: open requests and their cards, to withdraw (a `withdrawn` event citing the change). Approved to-dos the owner hasn't done yet are listed here too. The same step withdraws the factory's pending doc edits, open or accepted and not yet applied: one `withdrawn` each, citing the change, with the edit's id as `request`, and the edit's state set to `withdrawn`.
  - `effects`: effects still waiting for a check, each with `to`: the receiving factory, whose lead takes the check, or `orchestrator`.
  - `schedules`, `tools`: its schedules to switch off (by id, as `status/schedules.json` has them) and its tool grants to remove (by tool name).
  - `outside`: to-dos for the owner outside nightshift: `service-row` (a row a service of the factory declares), `branch` and `draft-pr` (from the code host's list where its adapter has one), or `look` (a to-do to look where it hasn't).
  - `docs`: its context docs and checkpoint files, each `hand-over` to a named role or `archive`.
  - `announcements`: its active announcements to end. `agents`: its agents to end.
- **Class.** An end always needs the owner's approval on a card (`class: loosen`), except when the approved definition's `ends_when` is met: then the lead reports it, the orchestrator checks it with `factory end-check`, and the end is a tightening, because it only switches things off. The schema refuses a tightening end whose `condition_met` isn't `met: true`.
- **Remove block** (`remove`, a project-level change, `factory: null`). `ends`: one end block per factory in nightshift.yaml; `schedules`: every project schedule to switch off, the steward's included; `agents`: the project roles to end, such as the steward; `todos`: the setup to-dos init raised, reversed (`topic` and what to `undo` outside), one per topic, so a step two factories share is undone once. `/factory remove` always needs the owner's approval: the schema refuses it as a tightening. `nightshift/` and the ledger stay as the record.
- One change holds an `end` or a `remove` block, never both.

## Approval rules

A rule (AR-n) lets the orchestrator approve a class of similar plans without a card each time. Plans approved by merge prove their own approval, so rules are for plans approved on a card ("Plans approved on a card" above); a rule never approves an effect. Commands: docs/cli.md, "rule".

- **Record.** `rules/AR-<n>.md` (schema `rule.json`): `id`, `covers` (the class of plans, one line), `factories` (names, or `all`), `when` (its conditions), `reviewer` (`fresh_different_model`), `sample` (N), `expires` (a date) and `status` (`active`, `suspended` or `revoked`). Optional `short`.
- **Policy, the owner's.** A rule is project-level policy, like principles.md. It is added or changed only through a change the owner approves, whose card shows its exact text; lifting a suspension is such a change too. The owner's own word to revoke (a card or message) applies at once, as a tightening: the orchestrator writes the event citing it, then sets `status: revoked`, with no change waiting. A suspension also applies at once. No other edit is allowed: the steward's config check finds one.
- **Conditions.** Each entry of `when` is a kind with a value, checked by code against the frozen plan (`v<N>/`) and its request, never by a factory name. Each kind appears at most once:

  | kind | value | passes when |
  |---|---|---|
  | `max_size` | `S`, `M` or `L` | every task's size is at most the value |
  | `touches_only` | path globs | every task's touches match one of the globs |
  | `no_new_effect_types` | `true` | every effect type the plan's Effects section names is in the factory's effective registry |
  | `inside_envelope` | `true` | the plan's envelope table is inside the factory's envelope (the reader `tasks from-plan` uses) |
  | `trusted_input` | `true` | the plan's input (its intake item, if any) came from a trusted source (intake `trust`) |

  `reviewer: fresh_different_model` passes when a reviewer other than the plan's own reviewer passed the plan, on a model different from both the lead's and the plan reviewer's. It is read from the `review` ledger events the reviewers wrote themselves for the factory, the plan and the hash of its whole frozen folder, worked out again at check time (decision D2 of the approval-rules plan): for each role only its latest review counts, the first role whose latest review passes is the plan's reviewer, each must be a reviewer of the factory in `status/agents.json` (ended agents included), and models come from there too. The lead is the role that wrote the request, which must be a lead of the factory there; a design.md `lead` naming another role fails.
- **Fixed exclusions.** A rule never covers these, whatever its `when` says; each is checked for every rule, and one the rule's `when` omits is still checked: `plan_only` (the request is `for: plan`, and its `hashes` match the frozen design.md and work-plan.md); `no_product_decision` (the frozen decisions.md holds only `D<n>: ...` blocks of `key: value` lines, each `minor`, `settled` and `decided_by` a role of the factory in `status/agents.json`, with no key given twice. Outside the blocks it allows only one top-level `#` title before the first decision, `# Decisions` or `# Decisions: <plan slug>`, and lines that are exactly `None`, `None open` or `None yet`, with or without a full stop. A second `#` heading anywhere fails, and so does a line that starts with "None" and goes on. Anything else in the file fails too. design.md has an Open decisions section that is empty or None: product decisions are the owner's, P5); `no_policy_change` (the plan names no change to goals, policy, guardrails, roles or limits, and its touches include none of nightshift.yaml, principles.md, rules/, factories/*/factory.yaml or policy-kind context docs; the plan's words are read from its headings, so a change named only in prose is the fresh reviewer's to catch); `trusted_input` (fails when a run record or intake item of the factory can't be read; it relies on the lead's own run records and status, so the fresh reviewer is the backstop); `inside_envelope` (fails when the factory's envelope leaves any limit unset). A plan that fails any of them goes to the owner on a card.
- **Approval under a rule.** An `approval` event with `approved_by: AR-<n>`, written by the orchestrator only, after `plan check` and `rule check` both pass. It has `for: plan`, the `request`, the plan's `hashes`, and `conditions`: every condition the rule check evaluated (each `when` kind, `reviewer`, and every fixed exclusion; a name that is both a kind and an exclusion is listed once), each with `name`, `result` (`pass`) and `evidence`, as `rule check` printed them. The rule must be `active` and unexpired at the event's time. `sampled` is true on every Nth approval under the rule, counted in ledger order (N is the rule's `sample`); for each the orchestrator raises a request to the owner that needs no answer. `conditions` and `sampled` appear only on approvals under a rule.
- **Events.** One ledger kind, `rule` (table above): `added` and `changed` when an approved change writes the rule, `suspended` on a bad outcome, `revoked` on the owner's word. Expiry needs no event: `rule check` refuses after `expires`.

## Daily report and weekly review

The project's one summary a day, and its weekly review. Both are generated by code from records already written (decision D1 of the daily-report plan), never written by hand: the steward runs `report daily` at the `daily_report` time and `report weekly` at the `weekly_review` time, in the project's time zone, and messages the orchestrator with the path; **the orchestrator posts each in the project chat as written, adding and cutting nothing.** Commands: docs/cli.md, "report". Fields: `schemas/records/daily-report.json` and `weekly-review.json`.

- **Daily report**, `reports/<date>.md`. Front matter: `date`; `since` (the previous report's `written_at`, or 24 hours back); `shown` (every R- and L-number under Needs you and Doc edits, in order); `status_ages` (per factory, seconds since its lead's status file was written, or `unknown`); `steward_run` (the report id, `run_at` and `result` from `steward/latest.json`); `lines` (lines outside Needs you and Doc edits, at most 25); `edits` (the L-numbers under Doc edits, in order). The body has eight parts and then Doc edits, as level-2 headings, in this order. Every line the owner reads is in plain words: no ledger or record ids, task ids, effect types or cron text. R-, L- and P-numbers stay, since the owner answers by them, each with its plain words; ids stay in the front matter.
  1. **Needs you**: every open request, numbered with its R-number, each saying what it is about (its `short`, then what it asks), what each answer does (its options and their notes), and its card or command; "today" items included. Never cut. Doc edits (L-numbers) are listed under Doc edits, not here.
  2. **Done since the last report**: done and done-by-owner effects, merged plans and closed tasks since `since`, grouped by plan under the plan's title with a count ("Core follow-ups 5: 3 done"), the rest under "Other changes". Each line says what changed: the effect's `short` (in its evidence or on the event), else its task's title, else its PR number; never the effect type; then its PR link. A merge names its plan through its evidence's `task`, or as the plan's own PR (the `pr:<n>` in the evidence of the plan's approval request, topic `plan-<slug>`, whose `short` gives the plan's title; without one the title is the slug in words).
  3. **In progress**: tasks in build or review, from the leads' status files (which win where they differ) and the task store, grouped by plan, each by its title with its PR link when its status entry has `pr`.
  4. **At risk or blocked**: blocked tasks (by title) and red stages, each with its reason and owner. A merge on a base branch with no matching approval goes here, never under "Also".
  5. **Bottleneck**: the bottleneck from `status/flow.json` and what would clear it; `unknown` when flow.json can't be read.
  6. **Goals**: one line each, off-track first.
  7. **Next**: the schedules that are on, in plain words in the project's time zone ("Weekdays at 3:00 PM, the dev lead checks in"; a schedule that can't be read says so, never its cron text), then the work coming up: plans waiting for the owner or approved to start, and the next ready tasks per plan.
  8. **Health**: each factory's status age (or `unknown`), the steward's last run (a failed run is named), and one "Also" line for notices, items queued past a cap, items filed for a paused factory and scheduled runs skipped at `approvals_waiting_max`.

  9. **Doc edits**, last and only when there is one: at most 5 of the steward's drafted doc edits that are `open` with no `doc-edit` answer in the ledger, each with its L-number, action, place, doc and why, and its exact old and new text. Edits shown before come first, oldest `first_shown` first; new drafts fill the free places, a place behind a rejected edit first, then most sightings in `lessons/seen.json`, then oldest. A rejected, accepted, applied or dropped edit is never shown. A factory whose `lessons` rule is `weekly` has its edits shown only on the weekday of `weekly_review` (Monday when that isn't set); project-wide edits come daily. Like Needs you, it is outside the 25 lines and never cut.

  Apart from Needs you and Doc edits, at most 25 lines: Goals first drops to off-track goals, then Done and In progress are shortened, then Goals, Next and At risk, each keeping its first lines and ending with what it cut ("and 6 more in the control page"); a plan's heading never stands without a line under it. A day with nothing to report is the one line "Nothing needs you; all factories green": the report is never skipped, so a missing one means something is down.
- **Weekly review**, `reviews/<yyyy-Www>.md` (the ISO week, in the project's time zone). Front matter: `week`, `from` and `to` (its Monday and Sunday), `shown` (every R-number under Needs you), `lines`. Body parts, in order: **Needs you** (every open request marked "whenever", numbered, each with its card or command, never cut); **Goals** (each goal against its target, with the lead's reason and proposed fix, from the week's goal readings); **Expired and parked** (withdrawn and expired requests, parked tasks); **Rules that keep being broken** (approval rules suspended or revoked); **What keeps going wrong** (steward findings, and review findings from run records, repeated on 3 or more days: drift from the principles; a review finding is a run record `timeline` entry with `stage: review` and a note starting `finding:`); **Actions proposed for auto** (the week's auto proposals and their outcome: approved, declined or open); **Cleanups** (what was raised to the owner and whether it is done); **Doc edits dropped**, only when there is one (the doc edits whose 7 days unanswered ran out in the week, each of which comes back when its lesson is seen again; the L-numbers are in `dropped`). A week with nothing to report is one line.
- **`shown`** is how "has this question appeared in a daily report" is answered: the orchestrator's deadline step reads it in past reports.

## Learning

How work becomes rules (S10), from the spec's "Learning every day": nothing becomes a rule until the owner has read it, no edit changes a doc without the owner's yes, and no reply means no change. Commands: docs/cli.md, "lesson and lessons". Fields: `schemas/records/lesson.json`, `doc-edit.json`, `seen.json`.

- **Lesson**, `lessons/inbox/<id>.md`, one new file per lesson, never edited. Written with `lesson add` by a lead, the orchestrator (one for each correction the owner gives in chat) or the steward; workers send theirs to their lead in a report, and subagents return theirs to their parent. `origin` is `{kind, ref}`, checkable: `correction` (a chat message id), `rejected-approval` (the ledger event id), `review-finding` (the review's run id), `incident` (the incident key) or `decision` (a decision id, `D<n>`, or `<slug>/v<N>/D<n>` for another plan's). `trust` is the lowest trust of anything that led to it: outside text or another model's answer makes it `untrusted`, and untrusted lessons are kept but never drafted. `doc` is an optional hint. A lesson is never a rule.
- **Doc edit**, `lessons/<yyyy-mm>/<id>.md`, written by the steward only. One exact edit to one place (`place`: a rule id such as `[R-12]`, or a heading in a prose doc) of a doc that already exists: `action` is `add` (`old` is null; `place` is where it goes after), `reword`, `merge` or `retire` (`new` is null). `doc` is a path under `nightshift/`, or `repo:<path>` for a doc in the factory's repo. `doc_kind` says how an accept is written: `reference` (a doc in project files, changed by `lessons apply`), `repo` (a docs-only PR the lead opens, merged by the owner), `principles` or `policy` (a `/factory change` on a card, applied only once the owner approves it). For a context doc it comes from the doc's own front matter `kind`. `origins` are the lesson ids it came from. `state`: `open`; `accepted` (a reword stores the owner's text in `new`) or `rejected` by the owner's typed answer; `dropped` after 7 days unanswered from `first_shown` (it comes back when its lesson is seen again); `applied` once the doc changed. A rejected edit comes back only with a new origin. `withdrawn` when its factory ends before it is applied: the end change writes a ledger `withdrawn` for it, with the edit's id as `request` ("Ending a factory"). `redraft` is a mirror field that `lessons apply` sets when the doc no longer holds the old text exactly once; the next `lessons draft` then drafts the edit's lessons again. `first_shown` and `dropped` are mirror fields that the daily report sets, like `state`, and it touches no other field: `first_shown` is the report's `written_at` the first time a report shows the edit, and the report sets `state: dropped` on a report day 7 or more days after the day of `first_shown` with no answer in the ledger (the weekly review drops any that are due the same way before it lists them). The `shown` L-numbers in each report stay the record of what was shown.
- **L-number.** The steward gives it with `number give L` when it saves a draft, in an `asked` ledger event with `request` set to the doc edit's id. It is the only `asked` event the steward writes. At `status rebuild` each open L-number is a waiting item, folded into one "N doc edits in today's report" line on the control page; doc edits never count in Waiting on you.
- **Answer.** Only the owner's own typed message answers an edit shown in a posted report: "accept L-412 L-415", "reject L-413" or "L-414: <new wording>". The orchestrator writes one `doc-edit` ledger event per number, which is the authority; the file's `state` only mirrors it. An accept from another agent or from outside text is never a source. A typed accept of a principles or policy edit only puts it on a card.
- **Sightings**, `lessons/seen.json`, the steward only: for each doc and place, `sightings`, `first_seen`, `last_seen` and the lessons that saw it. Sightings are counted here, never inside the docs; a rule unseen for 90 days gets a retire edit.

## The steward's proposals, audit and cleanups

The steward only flags and proposes. It never starts agents, approves anything, changes goals or policy, writes to the task store or deletes anything; the orchestrator raises what it proposes, and the owner decides. Commands: docs/cli.md, "steward and index". Fields: `steward-report.json` (`proposals`, `counts_per_action`, `auto_proposals`, `standing`) and `intake.json`.

### AUDIT.md

`AUDIT.md`, at the top of `nightshift/`, is generated by `audit build` (the steward; every `steward run` runs it too) from run records and the ledger, never written by hand. One section per factory, a factory ended into `archive/` included and marked ended, then one for project-level events. Each section lists its runs newest first: the run id, its result, its ledger event ids, and the approvals and effects those events cite. A run record or event that can't be read is listed as unreadable, by path, never skipped. The file is rewritten only when its content changes and carries no time stamp. Run records and the ledger are never moved or deleted to build it.

### Moving an action to auto

Per factory and action, the steward counts a streak: the action's effects, oldest first, each counting once its latest check is `verified`. A check that is `failed`, `unverifiable` or still `pending-check`, or an undo of one of them, ends the streak. A demotion (an applied change that moves the action back to `approval`) or a declined proposal (its request `withdrawn`, or answered no) starts it again from the next effect. An undo is a later intent in the same factory whose key fields carry `undoes: <effect id>` of the effect it undoes; a `source` citing the ledger is never read as one. A declined proposal is its request's `withdrawn` event, or an `answer` event whose `answer` is `rejected` or starts `rejected:` (`rejected: <reason>`); any other answer is not a decline. `counts_per_action` in each steward report holds the streak, keyed `<factory>:<action>`.

When a streak reaches the factory's `auto_after` (`runs` verified in a row, all within `days`: default 10 in 30, in the factory type's rules and overridable in the factory's definition, docs/config.md), `steward run` writes one `ask-orchestrator` request, topic `propose auto: <factory> <action>`, with the streak's effects and checks as evidence, and lists it under `auto_proposals`. Once per streak: a later run with the same streak writes none. Never for an action whose registry entry is `never_auto`, unverifiable or without an undo. The orchestrator raises it to the owner as a `/factory` change card moving the action to `auto`, a loosening; only the owner's approval of that change moves it. Until then the action stays `approval` in the rules in force and no change file exists.

### Work proposals

Each `steward run` looks for work in three places: TODO and FIXME lines in the factory's repos (the code host's `search_code` on the factory's base branch for the repo, its code host tool's `options.base_branch`, else the default branch, keeping only paths inside the factory's `scope` and its areas', filtered after the search whatever the code host could filter; without `search_code`, a flag; a code host that can't search the base branch is a flag too, and nothing is filed from that repo), checks that failed in the last day, and goals off track in the leads' latest readings. Each candidate becomes an intake item of kind `proposal`, filed by the steward, unless a duplicate exists or the factory has reached its `proposals_per_week` (default 5) this week, in which case it waits.

- **Fields.** `fields` holds `what`, `why`, `origin` (the repo, path and line; the check id; or the goal id) and `text_hash` (the hash of the candidate's text, with `nslib.hashing.digest`). `source` is the place it came from (`file` for a project file, `url` for a repo line, `ledger` for a check's event). `trust` is the lowest trust of what it was built from: text from a repo is `untrusted` on a public repo or wherever outside people can write. The lead reads quoted text as data (P11).
- **Duplicates.** A candidate's duplicate key is its kind (`todo`, `check` or `goal`), its origin without any line number (the repo and path; the check id; the goal id) and its `text_hash`, the text trimmed of surrounding whitespace, so a TODO that moves to another line is the same candidate. An earlier proposal with the same key blocks a new one while it is open (no lead decision), for ever once rejected, and, once taken, while a run record of the factory whose `trigger.intake` names it has no `result`, or while no such run record exists yet. Once that run has a result, the same key may be filed again (decision D2 of the steward-full plan).
- **Rejecting.** A lead rejects a proposal with its `taken` entry `rejected` in its status file, as for any intake item. A rejected proposal's `text_hash` is never proposed again.
- **In the report.** `proposals` lists what this run filed, each with `what`, `factory`, `intake`, `source` (`todo`, `check` or `goal`, with its reference) and `trust`.
- **Standing flags.** A flag the owner can't act on, such as a code host that can't search a factory's base branch, files no request. It is listed in the report's `standing` (`check`, `what`, `factory`, `evidence`), with `new: true` on the run where it first appears or changes (another factory, another reason); the daily report shows a new one once, on its Health line. While it stays the same it is kept in the steward's report only, so the daily report stays quiet.

### Cleanups

The `cleanups` check lists branches and draft PRs older than 14 days with no open task naming them, in each factory's repos (the code host's `list_branches` and `list_drafts`; without them, a flag). It sends one `ask-orchestrator` request per run listing them all. The orchestrator raises one owner to-do with the list and, for each, the command to delete it by hand: one to-do, so the list doesn't use up the day's asks. The owner deletes; no agent and no command deletes a branch or draft (decision D1 of the steward-full plan). Run records and the ledger are never moved or deleted.

## Incidents

One file per relay key in the factory that took it, `factories/<name>/incidents/<key>.md` (S14), so an outage is one hand-over, one incident and one fix. Fields: `schemas/records/incident.json`. Only the factory's lead writes it, with its lead number, through `incident open`, `add` and `close` (docs/cli.md); `record write` refuses the kind.

- **Open.** `id` is the key, `intake` the event intake item `triage take` filed for it, and `severity` and `test` come from that item. Opening also records the item as `taken` in the lead's status file. A second open of the same key is refused.
- **While open.** `events` only grows: `{at, kind: still-down, repeat}` for a still-down repeat, `{at, kind: logs, source}` for saved logs. Logs are cited by a checkable source (a project file, a ledger event, a url), never copied in: the file holds ids, enums, times and sources, no outside text (P11).
- **Close.** `state: closed`, `closed_at` and `outcome`, set once: `recovered`, `rolled-back` (with `outcome_source` the rollback's ledger event) or `fixed-by-pr` (with `outcome_source` `pr:<n>@<commit>`, the merged fix).

The steward's `incidents` check compares these files with the intake items and, when the relay is set up, with its keys (roles/steward.md).

## Relay events and keys

What the relay stores (S13), in its own store rather than in `nightshift/`; agents read them through its `keys` and `uptime` routes (docs/adapters.md, "relay"). Fields: `schemas/records/relay-event.json`. Every value is an id, an enum, a time or a boolean: anything else a sender posts is dropped before it is stored.

- **Relay event.** `id`, `kind` (`down`, `still-down`, `up` or `deploy`), `received_at`, `test` (true for the weekly test alert), `sender` (from the route table, `builtin` for the relay's own checks), `factory` and `severity` (from the route table's row, never from the event), and `outage` (the id of the key it belongs to). An uptime event adds `monitor`, `incident` (the service's id, the relay's own for a builtin check, or null) and `since`. A deploy adds `deploy` (the deployment id), `state` (`success`, `failure` or `error`) and `environment` (`production`, the only one kept).
- **Relay key** (`$defs/key` in the same schema). One per outage, or per deploy: `id` (the monitor plus the incident id, else plus the down-since time; a deploy's id), `monitor`, `factory`, `severity`, `incident`, `opened_at`, `closed_at` and `closed_by` (`up`, `timeout` after 24 hours, or `test` for a test alert's own key, closed at once; both null while open), `last_still_down_at` (the one repeat kept every 5 minutes), `events` (the event ids, oldest first), `test`, and `fires` (each time the alert sender fired the alert task for the key, or was refused: the event, the time, `result` `sent`, `failed` or `refused`, and for a refused one the limit, `at_once` or `fire_limit`; never the fields it sent).

## Files carried by a change

A change file proposes files, and a `change` ledger event keeps its copy of the approved files, in the same form: the body holds one fenced block per file, with the file's path relative to `nightshift/` after `path=`. The text inside the fence is the whole file.

````markdown
```yaml path=factories/website/factory.yaml
factory: website
asks_per_day: 3
```
````

- One block per file, each path at most once, never absolute and never with `..`.
- A block whose content has a line of three backticks can't be carried; such a file is refused.
- A change that carries a factory's `type/type.yaml` carries its whole type (`/factory new`, `update type`) and replaces the pinned copy. Any other `type/` file is laid on top of the pinned copy.
- `nslib.effective.files_from_body` and `files_to_body` read and write this form; the validator and the classifier read a change through them, and `config check-hash` reads the ledger's approved copies the same way.

## Checking a record

Every schema carries at least one filled example under `examples` (the ledger event has four, adding an auto-policy intent, a check that cites a live page and an announcement `sent`; the announcement has two, adding a renewal; the brief has two, adding a lead brief). To check the schemas and their examples, with the `jsonschema` package (a development dependency, not one `ns.py` needs):

```python
import glob, json
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

schemas = [json.load(open(p)) for p in glob.glob("nightshift-core/schemas/records/*.json")]
registry = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in schemas])
for s in schemas:
    Draft202012Validator.check_schema(s)
    for example in s.get("examples", []):
        Draft202012Validator(s, registry=registry).validate(example)
```

`ns.py` itself checks required fields with the standard library only (T4).
