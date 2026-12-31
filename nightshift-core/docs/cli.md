# ns.py command reference (core)

`ns.py` is the one script in the core skill. Agents call it to do file work that must be exact: ids, hashes, records, ledger events, numbers, status files, effect steps, config checks and adapter calls. Records stay plain markdown, so a person or an agent can still write one by hand when the script can't run (spec, "What the skill really provides"); the steward then checks it against its template.

This file is the contract that lets wave 2 build in parallel. It lists every core command, its arguments, its output and its exit codes, and names the task that builds it. Field lists of records and events are in `docs/formats.md` (T2); config and adapter shapes are in `docs/config.md` and `docs/adapters.md` (T3). This file doesn't repeat them.

A command here may be changed only by a reviewed PR that edits this file. A builder who needs a change raises it to the orchestrator instead of working around it.

## How it is called

```
python3 <skill>/scripts/ns.py [--root PATH] [--role ROLE] [--run ID] <command> <subcommand> [args]
```

| Option | Meaning | Default |
|---|---|---|
| `--root PATH` | The project's `nightshift/` folder in project files | `$NS_ROOT`, else `./nightshift` |
| `--role ROLE` | The caller's role, such as `orchestrator`, `website-lead`, `coder-1`. Every write records it, and writer rules check it | `$NS_ROLE`; required for any write |
| `--run ID` | The caller's run id, copied into what it writes | `$NS_RUN`, else none |
| `--now ISO` | Fixed clock, for tests only | the real UTC time |

Every factory command also takes `--factory NAME`. Commands that read a body take `--from FILE`, or `--from -` for stdin; the body is markdown with YAML front matter. `--set key=value` (repeatable) sets one front-matter field; a value in JSON form (`[...]`, `{...}`, numbers, `true`) is parsed as JSON.

## Output

stdout always carries exactly one JSON object, and nothing else:

```json
{"ok": true, "command": "record write", ...result fields}
{"ok": false, "command": "record write", "error": {"code": "refused", "message": "refusing to overwrite requests/x.md"}}
```

Human-readable notes go to stderr. Paths in output are relative to `--root`. Hashes are 64 lowercase hex characters from `nslib.hashing.digest` (one function for every hash, see below). Times are UTC ISO 8601 with a `Z`, to the second.

## Exit codes

Every module reports failure by raising one of the errors in `nslib/__init__.py`; ns.py turns it into the exit code and the JSON `error.code`. Adapters use the same errors.

| Exit | `error.code` | Error class | Meaning |
|---|---|---|---|
| 0 | | | Done. A check that passed, or a result that is simply recorded (an effect check that failed is still a successful write) |
| 1 | `check_failed` | `CheckFailed` | Ran, and the answer is no: validation findings, a record that misses fields, a merge check that doesn't match, steward flags. The findings are in the output |
| 2 | `usage` | `UsageError` | Bad arguments, unknown command, malformed id, role or field |
| 3 | `refused` | `Refused` | Not allowed: would overwrite, wrong writer for this file or event, stale lead number, missing, void or expired approval, failed pre-check |
| 4 | `not_found` | `NotFound` | No such id, number, record, factory or file |
| 5 | `needs_owner` | `NeedsOwner` | Only the owner can settle it: config hash differs from the approved one, an effect with no result that can't be searched for |
| 6 | `outside_failure` | `OutsideFailure` | An adapter's outside call failed. Safe to retry later |
| 9 | `not_enabled` | `NotEnabled` | In the contract but not in this version (stage 2), or its module isn't built yet |
| 10 | `internal` | `NsError` or any other exception | A bug. The output carries the exception text |

## How ns.py finds the code (for T4)

ns.py is a table: a command name, or `command subcommand` where one command spans modules, maps to a module. Each module exposes `cli(argv: list[str], ctx) -> dict`. `argv` starts with the subcommand (`["validate", "--factory", "x"]`), without the command name. `ctx` has the attributes `root` (a `Path`), `role`, `run`, `now` (an aware UTC datetime) and `command` (such as `config validate`). The returned dict is the result fields; ns.py adds `ok` and `command`. A module reports failure by raising one of the errors in `nslib/__init__.py`; if the error has a `result` dict (findings, missing fields), ns.py merges it into the output next to `error`. If the module can't be imported (not built yet), the command exits 9. So later tasks add behaviour by writing their own module and never edit ns.py.

Adapter commands (`tasks`, `code`) load `adapters/<role>/<name>/adapter.py`, with `<name>` from the factory's config (a `tools` entry for that role with `adapter` set, when the command has `--factory`), else from `nightshift.yaml` `services.<role>` (a string, or an object's `adapter`). They look in `<skill>/adapters/` first, then in the repo's `nightshift-core/adapters/`. T15 packages `adapters/` into the skill. `adapter.py` exposes the same `cli(argv, ctx)`, and `ctx` also carries `adapter` (the parsed `adapter.yaml`) and `adapter_dir`. Before calling it, ns.py exits 9 if the subcommand's operation isn't in the manifest's `operations`; the commands built on top (`tasks from-plan`, `code merge-check`, `code capabilities`) skip that check, and so do the commands an adapter adds itself, which its `adapter.py` names in `ON_TOP`. For `tasks from-plan`, ns.py runs the card plan approval gate (`nslib.plans.card_plan_gate`, card-plans D2) itself before it calls the adapter, so every task store gets the same gate and no adapter calls it: a card plan that needs the owner's approval and has no matching approval event exits 3 before the adapter is asked, and the gate's `approval_needed` and `approval` join the adapter's result. The gate fails closed: without `--factory`, `--plan`, `--slug` and a whole-number `--version` it exits 2, and for a missing plan file 4, without calling the adapter. It reads sizes from the table under `## Tasks` (docs/plan-tasks.md), and a card plan with no such table needs the owner's approval.

Library calls other modules share, so there is one of each:

| Call | What it does |
|---|---|
| `nslib.records.parse_yaml`, `dump_yaml`, `split_front_matter`, `join_front_matter`, `read` | The one parser and writer for the YAML subset in docs/formats.md, for records and config alike |
| `nslib.records.load_input`, `parse_sets` | The `--from` and `--set` options |
| `nslib.records.missing_fields(schema, fields)` | Required fields from a record schema, conditional ones included |
| `nslib.ledger.append(ctx, kind, *, factory, source, hash, fields, body="")` | Writes any event kind (writer rules are the CLI's); stamps `policy_hash` unless `fields` gives it; an `intent` with no `effect_id` gets its own id |
| `nslib.ledger.events(root, *, kind, factory, effect, request, since)` | Events oldest first, each its front matter plus `path` |
| `nslib.adapters.resolve(ctx, role, factory=None)` | The one adapter loader: `(name, folder, manifest, module)`; also `name_for`, `find`, `manifest`, `has_operation`, `load` |
| `nslib.effective.policy_hash(root, factory=None)` | The policy in force (T6); `None` is the project's. The ledger uses it |

| Command | Module | Built by |
|---|---|---|
| `id`, `hash` | `nslib.ids`, `nslib.hashing` (command glue in T4's dispatcher) | T1, T4 |
| `record`, `ledger`, `number` | `nslib.records`, `nslib.ledger`, `nslib.numbers` | T4 |
| `status`, `agents` | `nslib.status` (`agents` through its `agents_cli`) | T4 |
| `status publish` | `nslib.page` | core-follow-ups-3 T1 |
| `effect` | `nslib.effects` | T5 |
| `config effective` · `config validate`, `config check-hash` · `config classify` · `secrets` | `nslib.effective` · `nslib.validate` · `nslib.classify` · `nslib.secrets` | T6 |
| `tasks` | task store adapter (`adapters/task_store/files/`) | T7 |
| `code` | code host adapter (`adapters/code_host/github/`) | T8 |
| `calendar` | `nslib.calendar`, over the calendar adapter (`adapters/calendar/files/`) | calendar T2 |
| `init`, `type`, `change`, `policy`, `setup` | `nslib.apply`, `nslib.policy`, `nslib.setup_todos` | T12 |
| `steward`, `index` | `nslib.steward`, `nslib.index` | T13 |
| `announce` | `nslib.announce` | S1 (announcements T2) |
| `plan freeze`, `plan check` | `nslib.plans` | S4 (card-plans T1) |
| `plan graph` | `nslib.plans` | core-follow-ups T5 |
| `flow`, `releases` | `nslib.flow` (through `nslib.status`'s `flow_cli`), `nslib.releases` | S2 (status-generators T2 to T4) |
| `factory end-check` | `nslib.endcheck` | S3 (factory-end T3) |
| `rule check`, `rule suspend`, `rule revoke` | `nslib.rules` | S7 (approval-rules T2, T3) |
| `relay health`, `relay keys` | `nslib.relay` | S13 (relay T4) |
| `host precheck`, `host status`, `host deploys`, `host logs` | `nslib.host` | S15 (host T3) |
| `triage line`, `triage take` | `nslib.triage` | S14 (incidents T2) |
| `incident open`, `incident add`, `incident close` | `nslib.incidents` | S14 (incidents T3) |
| `report daily`, `report weekly` | `nslib.report` | S5 (daily-report T1 to T3) |
| `report shown` | `nslib.report` | core-follow-ups-2 T2 |
| `audit build` | `nslib.audit` | S11 (steward-full T2) |
| `ask-model` | `nslib.other_model` | S9 (other-model T2) |
| `lesson add`, `lessons draft`, `lessons answer`, `lessons apply` | `nslib.lessons` | S10 (learning T2 to T5) |

## Commands

Each entry: arguments, then the result fields. "Writer" is the role allowed to run it when the spec names one; anyone else gets exit 3.

### id and hash (T1)

`id new <role>`
New id `<role>-<yyyymmdd>T<hhmmss>Z-<4 random>`. Result: `id`. Exit 2 on a bad role. Writes nothing; record commands make their own ids.

`hash <path>|-` · `hash --tree <dir>`
The one hash: sha256 of normalized bytes (UTF-8 text: BOM dropped, CRLF and CR to LF, trailing newlines to one; other bytes as they are). `--tree` hashes a folder (sorted `<relative path>\t<file hash>` lines over every file, hidden ones included, so nothing added under `type/` escapes the lock), used for a factory's `type/` lock. A path is taken as given, or else relative to `--root` (the form records use) or to the project files that hold it, so a file there needs no local copy. Result: `hash`, `short` (first 4 characters, as the owner types them). Exit 4 if the path is missing, 2 if a relative path names two different files.

### record (T4)

`record write <kind> [--factory NAME] [--lead-number N] --from FILE [--set k=v ...]`
Writes a new record from its template: makes the `id`, stamps the fields that docs/formats.md says every record has (such as `skill` and `written_at`) and the writer's `role`, filled from `--role`, checks required fields, writes it to its folder with the id in the file name, and refuses to overwrite. Kinds, folders and fields are in docs/formats.md; the kind names here are `request`, `change`, `intake`, `run-record`, `task`, `checkpoint`, `steward-report`, and two that `record write` refuses (exit 3): `incident`, written only by `incident` (below), and `calendar-entry`, written only by `calendar`. A task file's id is the task id it carries, not a new id. A steward report goes to `steward/<date>.md`, or `<date>-2.md`, `-3.md` for later runs that day, and is copied to `steward/latest.json`. A run record and a task file take `--lead-number N`, refused (exit 3) unless N is the writer's current lead number. Every name that becomes part of a path (factory, area, task id, request id) is checked against its pattern in the schemas first (exit 2). Top-level fields with an `enum` or `const` in the schema are checked too (exit 1, listed in `invalid`). A brief has no file (formats.md), so `record check-brief --from FILE` checks one without writing it (stamping `skill`, `written_at` and `role` as a write would, and returning them as `stamped`), and role files are written by a type's author, not by this command. Result: `id`, `path`, `hash`. Exit 1 if required fields are missing (listed), 3 on overwrite or wrong writer.

A checkpoint (`agents/<role>/state.md`) is the one record that is rewritten in place: `record write checkpoint --lead-number N` replaces it only when N matches the role's lead number in `status/agents.json` (exit 3 otherwise) and the result is under 4 KB (exit 1 otherwise). Every long-running role has a lead number there, the orchestrator and the steward included; each starts at 1 and rises only through `agents raise-lead`. Roles that aren't long-running (workers, reviewers, validators) keep no checkpoint.

`record append run-record <id> --lead-number N (--from FILE | --set k=v ...)`
Writer: the run's factory lead, with its current lead number. Adds entries to an open run record: each of `timeline`, `decisions`, `ledger_events`, `lessons`, `other_model_calls`, `probe_answers`, `goal_readings`, `reverted` takes one entry or a list, added after the old ones, which are never edited or removed. `result` and `result_note` can be set once; a run with a `result` is closed. Result: `id`, `path`, `added` (count per field), `hash`. A `reverted` entry is `{run, by}` (docs/formats.md, "Run record"): exit 3 when `run` isn't an earlier run of the same lead role and factory, or `by` isn't a `rollback_previous` done or done-by-owner event in the ledger. Exit 3 on a wrong writer, a stale lead number or a closed run, 2 for any other field, 4 if no such run.

`record check <path>...`
Checks records against their templates: required fields, allowed values, id format, id matches file name. A file that can't be read is a finding, not an error. Result: `findings` (path, field, problem). Exit 1 if any.

`record show <id>`
Finds a record by id. Result: `path`, `kind`, `fields` (front matter). Exit 4 if none.

### ledger (T4)

`ledger append <kind> [--factory NAME] [--source SOURCE] [--hash H] [--from FILE] [--set k=v ...]`
Writes one new event file under `ledger/<yyyy-mm>/`, never edited or overwritten. Kinds, the fields every event has and the fields each kind adds (such as `request` or `change`, given with `--set`) are in docs/formats.md; `role` (the writer) is filled from `--role` and `policy_hash` from the policy in force. Writer rules are formats.md's "Written by" column: only the orchestrator writes `asked` (except an L-number's, which the steward writes through `number give L`), `approval`, `answer`, `withdrawn`, `expired`, `change`, `hand-off` and `doc-edit`. Effect events go through `effect` (below), `rule` events through `rule suspend`, `rule revoke` and `change apply`, `asked` through `number give`, `announcement` through `announce` and `doc-edit` through `lessons answer`, not this command. A `review` is written only by a reviewer of the factory in `status/agents.json` (`ledger append review --factory F --hash H --set plan=<slug>/v<N> --set result=pass|fail`, H the frozen folder's `hash --tree`); its source is the frozen plan folder, and exit 4 if there is none. `--source` is the checkable source (a tap's message id, card id, message id, or `pr:<number>@<merge sha>`). An `approval` cites a tap, card, message or PR (`pr:<n>@<sha>`), or under a rule the rule file (see "rule"), an `answer` a card or message, and both, like `withdrawn` and `expired`, name a request that exists. Result: `id`, `path`. Exit 3 on a wrong writer or source, 4 if the request doesn't exist, 2 on an unknown kind, a missing field or a value the schema doesn't allow, an `approval` or `answer` with a `tap:` or `card:` source and no `--set option=<the tapped option's label>`, or one with a message or pr source that gives an `option`.

Every command that reads the ledger stops with exit 1, naming the file, if an event file can't be read or has no `kind`: numbers and effect states can't be trusted with an event missing.

`ledger list [--kind KIND] [--request ID] [--effect ID] [--factory NAME] [--since ISO]`
Result: `events` (id, kind, role, factory, written_at, path; an `announcement` event also has `action` and `announcement`), oldest first; within one second, in the order the files were written.

### number (T4)

Short numbers the owner types: R- (requests and to-dos), L- (doc edits), P- (releases). Never reused; each is given once in a ledger event (`asked` for R and L, `numbered` for P), and the map is always rebuilt from the ledger.

`number give R --for ID --hash H [--card ID]`
Writer: orchestrator. Writes the `asked` event and returns the next free number. Result: `number` (such as `R-88`), `event`. Exit 3 if `--for` already has an R-number (the existing one is in the error message). `find` and `rebuild` read all three kinds.

`number give L --for DOC_EDIT_ID --hash H`
Writer: steward, when `lessons draft` saves a draft (decision D1 of the learning plan; the spec: the steward gives L-numbers when it drafts an edit). Writes the `asked` event with `request` set to the doc edit's id and `hash` the doc edit's hash, and returns the next free L-number. It is the only `asked` event the steward writes. Result: `number` (such as `L-412`), `event`. Exit 3 for another role or if the doc edit already has an L-number (named in the error message); 4 if there is no such doc edit.

`number give P --for EFFECT_ID`
Writer: orchestrator; `releases` calls it for each new release, so it is rarely run by hand. Writes a `numbered` event (docs/formats.md, "Ledger events") for the effect whose intent id is EFFECT_ID, citing its `done` or `done-by-owner` event, and returns the next free P-number. Result: `number` (such as `P-12`), `event`. Exit 3 if the effect already has a P-number (named in the error message) or isn't done; 4 if there is no such effect.

`number find <number>`
Result: `for`, `hash`, `event`. Exit 4 if never given.

`number rebuild`
Rebuilds the whole map from the ledger. Result: `numbers`, `next` per kind. Exit 1 if the ledger holds a number twice.

### status and agents (T4)

`status rebuild [--only waiting,agents,schedules,tools,flow,releases,page]`
Writer: orchestrator. Rebuilds `status/waiting.json` from requests and the ledger, and `schedules.json` and `tools.json` from the applied config; `agents.json` is checked, not rebuilt (its entries come from `agents` below). Then it writes `flow.json` and `releases.json` as `flow` and `releases` do (below), and `page.json` last, which reads them. Rewrites a file only if its content changed; each carries `written_at`. Result: `written`, `unchanged`, `numbered` when `releases` gave P-numbers, and `notes` when a part needing `config effective` was skipped. Exit 1 with `findings` if agents.json has a problem, a request can't be read (the rest is still built), or a schedule has no applied `change` event to explain it.

How each part is built, so a compacted orchestrator gets the same files back:
- `waiting.json`: `items` are requests with an R-number and no `approval`, `answer`, `withdrawn` or `expired` event (`ask-orchestrator` requests never wait on the owner). An approval item has `held_by_freeze: true` (left out otherwise) when an active freeze holds one of its effect types for at least one role that could write the intent: its effect type and `hashes`, or for a request with neither, the registry entries whose `executor.operation` is its `for`; the writers are the entry's `executor.who` (the factory's live agents of that kind, and the orchestrator for an owner step). `plan_prs` are open `for: plan` requests whose evidence has `pr:<n>` (and a link, if any). `pending_checks` are effects whose latest check is `pending-check` and that belong to a factory; waiting.json's schema needs a factory and a `next_check_at`, so effects done but not yet checked, and project-level ones, are in `effect open`, not here. `queued` are open requests with no number yet whose factory reached its effective `asks_per_day` (asked events today, in the project's time zone) or `approvals_waiting_max`.
- `schedules.json`: the steward's daily run from nightshift.yaml, the daily report and weekly review only once an applied change switched them on (its `schedules_on`, which `change propose` works out and the change's hash covers; init counts, a time in the config alone never does, nor a rolled-back change or one whose file no longer matches its ledger event's hash), all of them listed but off after a `/factory remove` until a later init, and each factory's `schedule` triggers, waking the factory's lead, each with the change that created it (an existing entry keeps its `change`; a new report schedule gets the change that switched it on, any other new one the latest `change` event of its factory, or the project) and id `<factory or project>:<role>:<when>`.
- `tools.json`: the chosen services in nightshift.yaml and each factory's `tools`, keyed by what is behind each tool (its service role, or `connector:<name>`), never by a factory's name for it, keeping each one's last success and error. From the factories' event intake items (`triage take`) it also fills `triage`, with `run_today` (lines taken today in the project's time zone, one per key) and `running` (those no lead's status shows taken or rejected), and `last_alert_test`, the newest test alert's intake item as `event` with `result` `passed` once a lead took it, or `failed` if none had 5 minutes after `triaged_at`; until then, and with no event items, the earlier values stay.
- `page.json` (control page): written last, after the other status files and flow and releases, from those files, the leads' status files, the ledger and the announcements only, never from chat or a thread list. It holds counts, orders and inputs, never a state that depends on the clock (docs/formats.md, "Control page data"). Each factory's block reads every lead status file of the factory (`status.json` and each `status-<area>.json`): tasks and lists are summed, `written_at` is the oldest file's and `state` and `reason` the worst area's (incident, blocked, setup, running, paused, idle, ended, worst first). An ended factory keeps its block, read from its archive folder, with `ended_at` from its end change; the page drops it 7 days later. A status file that can't be read doesn't stop it: the file is listed with `readable: false` and named in `notes`, and its block shows "unknown", never "ok"; the exit code doesn't change for it. `published` keeps what `status publish` recorded (`artifact`, `recorded_at`, `replaced`).

`status write --factory NAME [--area AREA] --lead-number N (--from FILE | --set k=v ...) [--host [--target T]]`
Writer: that factory's lead (that area's, with `--area`). Writes `factories/<name>/status.json` (`status-<area>.json` with an area) from a JSON or YAML body, stamping `factory`, `lead_number`, `skill`, `written_at` and, for a task store that confirms its writes, `unconfirmed_writes` (tasks whose last change no second session has read back yet); rewrites only on change. With `--host`, it first reads `host status` and adds one reading, `{at, host: {target, live, check}}`, after the body's `readings` (else the file's own). The newest 24 readings are kept. A failed read is that command's exit code, and nothing is written. Result: `path`, `written`. Exit 3 if the caller isn't that lead or N isn't its current lead number, 1 if required fields are missing (listed).

`status publish --artifact ID [--replace]`
Writer: orchestrator, after it has published the control page (roles/orchestrator.md); the command itself publishes nothing. Sets `published.artifact`, `published.recorded_at` (now) and `published.replaced` (the id it replaced, or null) in `status/page.json`, and keeps every other field. The same id again is a no-op with the same result. Result: `artifact`, `replaced`, `path`, `written`. Exit 2 on an id page.json's schema refuses; 3 for another role, or for a different id while one is recorded unless `--replace` is given (republish the same artifact; replace only one that is gone); 4 if there is no `status/page.json` yet (run `status rebuild`); 1 if it can't be read.

`status tool-result <name> [--factory F] (--ok | --error TEXT)`
Writer: orchestrator. Records one use of a tool in `status/tools.json`. `<name>` is its key there (a service role, or `connector:<name>`), or with `--factory` that factory's name for the tool, which is looked up to its key: `--ok` sets `last_success_at`, `--error` sets `last_error_at` and `last_error` (the adapter's failure kind and a short reason, such as `rate: 403 from the code host`; never a secret or outside text). The orchestrator calls it after its own adapter calls, and when an agent reports a tool problem (`blocked: tool:<name>:<kind>`, docs/adapters.md) or a tool success in its report; agents don't write status files themselves. Result: `name`, `written`. Exit 4 if the name isn't in tools.json (run `status rebuild --only tools` after the change that added it).

`agents set <role> --thread ID|coordinator --model NAME [--factory NAME] [--area AREA] [--kind lead|worker|reviewer|validator] [--deadline ISO]`
Writer: orchestrator. Records which thread holds a role, so answers are routed by role. `--thread coordinator` records a role reached by the coordinator route instead of a thread of its own (the orchestrator has none); messages to it go with `message_coordinator`. Only the orchestrator takes it: exit 3 for a lead, worker, reviewer, validator or steward, which each run in a thread of their own (the rule is in actions.md, "Answers"); rows already written are left as they are. Exit 2 for anything that is neither a thread id nor `coordinator`. The orchestrator and the steward are the roles of those names and no other role can take their kind. `--deadline` stores a transitory agent's brief deadline (docs/formats.md, "Agents"); a later `agents set` without it keeps the stored one. Exit 2 for a deadline that isn't an ISO time, or one given to a lead, steward or orchestrator. Result: `role`, `thread`, `lead_number`.

`agents raise-lead <role> --from N`
Writer: orchestrator. Raises the role's lead number from N to N+1 for a replacement (spec, "Replacing a lead"). Exit 3 if the current number isn't N. Result: `lead_number`.

`agents end <role>`
Writer: orchestrator. Marks an agent ended: the entry stays with state `archived` and `ended_at`, so its start still counts toward `threads_per_day`. An ended agent holds no role (no kind, no writes), and `agents set` and `agents raise-lead` refuse an ended role, even on the same thread: start the new agent under a new role name. Ending twice is a no-op. Exit 3 for the orchestrator or the steward, which don't end. Result: `role`, `state`, `ended_at`.

`agents remove <role>`
Writer: orchestrator. Drops the entry, for example an ended agent whose start is before today. Result: `role`.

### effect (T5)

The steps every outside effect goes through, each a ledger event. Everything is read from the effect's entry in the factory's effective rules, never from its name. Adapters add only their own pre-check, search and check hooks (docs/adapters.md, "Effect hooks"). A chosen adapter that isn't installed exits 9; an effect with no adapter (by hand, a connector) skips the hooks.

`--key` is a JSON object or `name=value,name=value`. It must hold every field the entry's `key` lists; other fields are kept as context for the adapter. The intent stores them as `key_fields`, and `effect_key` is the key fields alone in registry order, `repo=app;pr=42;head_commit=9f8e7d6`. A `SOURCE` is `card:<id>`, `message:<id>`, `ledger:<id>`, `file:<path>`, `url:<url>` or `pr:<number>@<commit>`.

`effect intent <effect-type> --factory NAME --key KEY --content-hash H (--approval LEDGER_ID | --auto POLICY_HASH) [--source SOURCE]`
Runs the pre-check: the effect type is in the effective registry; the caller's role kind is in the entry's `executor.who` (the orchestrator writes the intent for an owner-only step); the approval was written by the orchestrator, is approved by the owner, is `for` an effect, merge or plan in this factory, cites a card, message or PR, covers this content hash (directly, or in `hashes` under this effect type), and its request isn't expired or withdrawn; or the action is `auto` under the policy hash in force and the entry isn't `never_auto` and has an undo and a way to verify; then that no active announcement holds the effect type for this intent (a freeze: its `holds` names the type, and its audience is `all`, this factory, or the caller's role; nothing else, such as an extra `--key` field, plays a part); then, if no earlier intent with the key is open or done, the adapter's own pre-check. The script can't read chat: confirming the approval's author by reading its source is the orchestrator's step when it writes the approval, re-checked daily by the steward. Then writes the intent, with `source` from `--source`, else the approval event, else the factory's POLICY.md. Result: `intent`, `policy_hash`, `effect_key`. Exit 3 if the pre-check fails (reasons listed) or the key was already done; exit 3 with error code `frozen` if a freeze holds it, naming the announcement and its expiry (result `announcement`, `expires_at`), with nothing recorded, so it can be tried again once the freeze ends or expires. A rollback freezes too, with no announcement: when the host adapter declares `hold_after_rollback`, a merge or deploy effect (a type whose `release_kind` is `deploy`) of a factory with that target is `frozen` from a `rollback_previous` done or done-by-owner for the target until a later `promote` done for it (result `rollback`, the done event, and `target`); `rollback_previous` and `promote` themselves are never held; 5 if an earlier intent with the same key has no result (run `effect recover` first). Nothing is searched or written before the caller's own checks pass.

`effect done <intent-id> --from FILE | --set k=v ...`
Writer: the role that wrote the intent; refused for an owner-only effect. Records raw evidence: object id, URL, status code, content hash, and `content_matches` (the evidence's content hash, if given, equals the intent's). Result: `event`, `content_matches`.

`effect done-by-owner <intent-id> --source SOURCE [--set k=v ...]`
For a step the owner does by hand. Writer: orchestrator, which first reads the owner's card, message or PR by id and cites it. Result: `event`, `content_matches`.

`effect not-done <intent-id> --source SOURCE [--set k=v ...]`
The owner says an open intent's effect never happened. Writer: orchestrator, which first reads the owner's card or message by id and cites it (only `card:` or `message:`). Writes a `not-done` event that closes the intent, so a new intent with the same key may go ahead. Result: `event`.

`effect check <intent-id> --result verified|failed|unverifiable|pending-check [--next-check-at ISO] [--source SOURCE] --from FILE | --set k=v ...`
Writer: a role of the entry's `checker` kind that neither wrote the intent nor the `done` (exit 3). Refused before a result, after `not-done`, after a final check (`verified`, `failed`, `unverifiable`), and for `verified` when the content applied differs from the intent's. `pending-check` needs a future `--next-check-at`, stored in UTC. Result: `event`, and on `failed`, `move_back` (the action, when it is auto now, else null) and `urgency: now`, for the orchestrator to apply as a change.

`effect recover <intent-id>`
For an intent with no result: asks the adapter's search hook for the key. Found: writes `done` from what it found, with `recovered: true` and `acted_by` (the intent's writer). Certain it never happened: writes `not-done`. Result: `found`, `event`. Exit 5 if the effect can't be searched for or the search can't tell; the owner then decides (`done-by-owner` or `not-done`). Never retries the effect.

`effect open [--factory NAME]`
Intents with no result, effects done but not yet checked, and pending checks with their next time. Result: `open`, `unchecked`, `due` (each with `overdue`).

### config and secrets (T6)

`config effective --factory NAME [--change ID]`
The effective rules: type plus factory.yaml, merged by the rules in docs/config.md. With `--change`, the proposed change applied on top. Result: `effective`, `hash`.

`config validate (--factory NAME | --all) [--change ID] [--write-into-change]`
Every validator rule in the spec (schema, area overlap, provides, primaries for overlapping inputs, roles, principle ids, models, other-model tool for leads only, auto effects have check and undo, schedules with time zones and the steward before the report, lock hash, action names in the registry, no secrets). `--write-into-change` appends the output to `changes/<ID>.md`. The relay checks (nightshift.yaml's `relay` block, and every relay route a tool or a `tool:route` grant names, docs/config.md) report under `schema` and `roles`. Result: `findings` (rule, path, message), `checked_hash`, and `notes` (the same shape) when there are any: told, never refused, such as a grant of a reserved relay route that isn't built yet. Exit 1 if any finding.

`config classify --change ID`
Result: `class` (`tighten` or `loosen`), `reasons`. Anything not on the spec's fixed tightening list is a loosening.

`config check-hash (--factory NAME | --all)`
Compares factory.yaml and `type/` with the last approved hashes in the ledger, and `nightshift.yaml`'s major version with the running skill. Result: `matches`. Exit 5 on a mismatch (which file, approved and current hash).

`secrets scan <path>...`
Result: `findings` (path, line, kind; never the secret). Exit 1 if any.

### init, type, change, policy, setup (T12)

`init --from FILE`
Writer: orchestrator. File work of `/factory init`: creates `nightshift/` with its folders, empty status files and `nightshift.yaml` (from FILE's body, a fenced block with `path=nightshift.yaml`), and proposes the init change, which carries nightshift.yaml and `principles.md` (FILE's block, else the one at the top of project files) and moves principles.md in when it is applied. nightshift.yaml is written at once so the init card's records have a project policy hash; nothing runs on it until the change is applied. Exit 3 if `nightshift/` already exists, unless an applied `/factory remove` left it: then init starts over in it, keeping the ledger, principles.md and the status files there, and drops the ended steward's entry so the init can start it again. Result: `created`, `change`, `hash`, `short`, `class`, `diff`.

`type copy <factory> --type DIR`
Writer: orchestrator. Shows the files a factory's pinned type copy is made of: `type/**` from DIR plus `type.lock.yaml` (source repo and commit from the packaged skill's `SOURCE.yaml` when DIR is a type inside the skill, else from DIR's git checkout; tree hash). Writes nothing: a type reaches `factories/<factory>/type/` only by a change, whose proposal names the type with `type_from` (below). Result: `lock_hash`, `files`, `body` (the files as fenced blocks). Exit 2 if neither tells where DIR comes from (then propose with `type_source`).

`change propose (--factory NAME | --project) --from FILE`
Writer: orchestrator. Writes `changes/<id>.md` (a factory's under `factories/<name>/changes/`) with the change to the effective rules: the files it carries (FILE's body, one fenced block per whole file, docs/formats.md), the `base` hash of each file it replaces, the diff, the class and the apply steps. FILE's front matter: `command` (required), `short`, and for `/factory new` or `update type` `type_from: DIR` (and `type_source: {repo, commit}` when DIR is neither in the packaged skill nor a git checkout), which adds the type copy and its lock. A new factory gets a minimal factory.yaml and its name in nightshift.yaml when FILE leaves them out. `/factory <name> pause`, `/factory all pause` and `/factory <name> resume` carry no files: the change records exactly what is switched off, or back on. A pause is a tightening; a resume is a loosening (it starts work again), so it waits for the owner's approval. Only init moves a file in; `moves` in FILE is refused. `/factory <name> end` and `/factory remove` carry no files either (see "factory end and remove" below); their change file is written to the project's `changes/`, because an end moves the factory's folder to `archive/` before its last steps run. Result: `id`, `path`, `hash`, `short`, `class`, `class_rule`, `diff`. Exit 3 if the factory is already paused (or isn't, for a resume). Init (`/factory init`, here or through `init`) exits 3 while another init change waits: proposed, not applied, and not rejected or expired.

`change apply <change-id> [--did STEP]`
Writer: orchestrator. Needs the validator's output in the change file with no findings (for this version of the change), and, for a loosening, an approval event for this change's hash whose request isn't withdrawn or expired. Runs the apply checklist step by step, recording each step's `done_at`; the first step copies the approved files into the ledger. A step only the orchestrator can do (start a thread, switch a platform schedule, message threads) stops the run with `waiting_on`; the orchestrator does it and confirms with `--did STEP`, or, for `agents` and `todos`, the check is read from `status/agents.json` and the requests. Result: `applied`, `status`, `steps`, and `waiting_on` (step, what to do, what is left) while one waits. Exit 3 without the validator output or the approval, if the change file was edited after it was proposed, if a file it replaces changed since the proposal, or while another change to the same factory is being applied; 1 if the validator has findings.

`change resume`
Writer: orchestrator. Finishes every half-applied change from its last recorded step (run on every wake, before `config check-hash`). Result: `resumed` (change ids finished), `waiting` (changes stopped at an orchestrator step, with `waiting_on`), `paused` (factory: the pause change in force).

`policy render --factory NAME`
Writer: orchestrator. Writes `factories/<name>/POLICY.md` from the effective rules, with exceptions above the type listed; rewrites it only when it changed. Result: `path`, `hash`, `policy_hash`, `written`.

`setup todos [--factory NAME]`
The owner's setup to-dos, built from the services and triggers actually used, each with its done check: the project's without `--factory`, else the factory's. Each has a `topic` (`setup:<scope>:<step>`); it is raised as a `todo` request with that topic and done once the request has an `answer` event. A to-do may also carry a `check` a script can run: `path_exists` (a path under nightshift/ exists) or `config_set` (a key of nightshift.yaml, or `<file>:<key>` for another YAML file under nightshift/, has a value); the core's "choose the adapter" to-do carries one and, once its request was raised, stays listed after an adapter is chosen (in nightshift.yaml or a `tools` entry, the lookup that raised it), first with its check passing, then, after the withdrawal, as done. `setup todos` runs the check and reports `check_passed` and `check_output` (which names the key or path, never a config value), and writes nothing: when the check passes, the orchestrator withdraws the request (a `withdrawn` event with the check output as its reason), and a to-do withdrawn while its check passes is done. A to-do with no `check` is the owner's alone. For a factory that takes alerts (an alert trigger switched on) the core adds `relay-route-row`: add the factory's rows to the relay's route table and redeploy it, with the rows to paste (one per target with an address); and, when the uptime adapter's `notifies_owner` is false, `outside-watcher`: a watcher outside the relay that checks those addresses and the relay's `health` address and tells the owner directly, naming the need, not a service. An adapter counts as installed when its `adapter.yaml` is there, with or without an `adapter.py`. `/factory end` lists the rows for removal among its outside to-dos, and `/factory remove` turns the raised to-do into an undo to-do. Result: `todos` (step, scope, topic, text, done_check, from, request, done, and for a checked to-do check, check_passed, check_output), `incomplete`.

### steward and index (T13)

`steward check [--only NAME,...] [--since ISO]`
The core checks: commits and merges on each code repo's base branch (the factory's code host `options.base_branch`, else the repo's default branch) against the ledger (via the code host at the repo's `repo_settings` address, for factories that have one), approval sources re-checked (a `pr:` source in the repos of the approval's factory; a failed lookup or a repo without an address is a flag), records against templates, checkpoints over 4 KB, schedules not explained by an applied change, task changes by someone other than the label's lead, announcements (an urgent one still unacked by a live thread after its resend, a chain renewed more than twice, one for a factory nightshift.yaml no longer lists), and a temporary factory whose `ends_when` (`factory end-check`) has been met for more than a day with no end change proposed (the check entry carries `met_since`, the time each met condition became met, roles/steward.md). Names: `commits`, `approvals`, `records`, `checkpoints`, `schedules`, `task-actors`, `announcements`, `end-condition`, and those that follow, each a flag with its evidence:
- `stale-docs`: a context doc whose front matter `watch` names a path or event newer than its `verified_against` (a commit on the factory's code host, or a date). Repo paths go through the code host's `commits_by_path` since that commit; project files are compared by file time. The flag goes to the doc's `owner`, who writes a lesson.
- `handovers`: a hand-off intake item that no lead's status file shows as `taken` within its stage limit.
- `tool-grants`: a run record entry (an `other_model_calls` entry, a tool named in its timeline or events) using a tool that its role isn't granted in the factory's rules in force when the run started.
- `plans-store`: after a run, a task a plan made that the task store lacks, or a task in the store that no plan or intake item explains.
- `cleanups`: branches and draft PRs older than 14 days with no open task naming them, through `list_branches` and `list_drafts`; one flag listing them all (docs/formats.md, "Cleanups").
- `incidents`: with a `relay` block, the relay's keys (`relay keys`) against each factory's `incidents/` and `intake/`: an open key over 30 minutes old that no lead's status shows `taken` (a deploy's key also counts as handled when `rejected`) and with no incident, and an open incident whose key is closed or no longer listed. Always, an event intake item (not a deploy, not `rejected`) over 30 minutes old with no incident for its key, and an incident whose `intake` isn't one of the factory's event intake items. With no `relay` block only the second pair runs and the missing relay is no flag; a relay call that fails is one flag, and the second pair still runs.
- `task-stores`: a task store with a local database, from its files (docs/adapters.md, "Confirming a write"). `steward run` first confirms its new generations. Flags: a save newer than the one in use that doesn't check out, and writes in the journal that no save holds and no earlier report named. Health items (standing flags): saves still unconfirmed after the run, older saves that don't check out, two restores from one save, writes that wait for the lead's next start, and conflicts already reported. The check's detail gives the number of saves and the newest one's size.
- `deploys`: with a `relay` block, each site target of a factory with a host tool, through the relay's `deploys` route since the last run: a production deploy that succeeded (live, or built and held) whose commit no merge event explains, and a rollback or promote the host made with no `rollback_previous` or `promote` done event for that deploy. A relay call that fails is one flag; with no `relay` block or no host the check is skipped.
A check whose code host operation is missing flags "can't run: code host has no <operation>" (docs/adapters.md, code_host). `--since` defaults to the last run's `run_at`. It shows what the run would file, the summary request included: `summary` (the open one the flags past the cap would join, else null) and `summary_done`, as the run's report would name it. Result: `checks` (check, result, detail), `flags` (check, what, evidence, factory), `standing` (health items, which file no request and don't change the exit code), `to_confirm`: approval events whose tap, card or message source only the steward can read (roles/steward.md), `requests` (how many requests a run would file now) and `requests_left_out` (what that count leaves out: the work proposals, which only a run files). Exit 1 if any flag.

`steward run [--since ISO] [--from FILE]`
Writer: steward. Runs every check, makes each flag an `ask-orchestrator` request (a flag whose request is still open keeps it; at most `steward_requests_per_run` new requests (docs/config.md); the flags past it share the one summary request, topic `steward-more`, filed once and joined by later runs while it is open, never edited, its question pointing to `steward/latest.json` with no count. Once nothing is over the cap, the report's `summary_done` names the open summary request, and the orchestrator withdraws it; a request named there that is still open on the next run is a flag (check `summary`)), runs `audit build`, counts each factory's streaks and writes an auto proposal request for each that reached `auto_after`, files work proposals as intake items (docs/formats.md, "The steward's proposals, audit and cleanups"), writes `steward/<date>.md` (a later run that day: `<date>-2.md`, `-3.md`, ..., never overwriting) and `steward/latest.json` (the newest), and regenerates `context/INDEX.md`. `--from` adds the steward's own findings, as front matter: `confirmed` (approval event ids it confirmed by reading their source), `confirmed_on_record` (card-sourced ones it passed on their recorded `option`), `taps` (what it read of each tap an approval cites, in the form roles/steward.md, step 1, gives; the run confirms or flags the approval from it, and exits 2 for a tap no approval cites or a reading that misses a field), `checks` and `flags` in the forms above, a flag with `events` too (the approval or answer events it covers); each list in `confirmed`, `confirmed_on_record` and `events` is event ids, and an id under `events` that isn't an approval or answer event exits 2. A flag's events leave `to_confirm` and are `followed` through its request until the owner's answer lists them under `settled` once (docs/formats.md, "Steward report"). Exit 3 if a run started less than 30 minutes ago. Result: `report`, `requests` (how many it filed), `requests_without_proposals` (those not from work proposals, the count `steward check` gives), `flags` (each with its `request`), `to_confirm`, `followed`, `settled`, `index`, `audit`, `proposals` (each with its `intake`), `auto_proposals` (each with its `request`). Exit 0 even with flags: they are recorded as requests. It deletes nothing and writes only steward-owned files, requests and proposal intake items.

`audit build`
Writer: steward. Regenerates `AUDIT.md` from run records and the ledger, `archive/` included (docs/formats.md, "AUDIT.md"), rewriting it only on change. Result: `path`, `hash`, `factories`, `runs`, `unreadable` (paths it couldn't read, also listed in the file), `written`.

`index build`
Writer: steward. Regenerates `context/INDEX.md` from the front matter of every doc in `context/` and `factories/<name>/context/` (a stub with `where: <place>:<path>` lists a doc kept outside project files), rewriting it only on change. Result: `path`, `hash`, `docs`, `written`.

### tasks and code: adapter operations (T7, T8)

docs/adapters.md (T3) owns each role's interface: its operations, their inputs and outputs, and the fallback when an adapter lacks one. This section only maps them to commands, so T7 and T8 build one thing. The rule: a subcommand is the operation's name with `-` for `_` (`open_pr` is `code open-pr`). An operation the adapter's manifest doesn't list exits 9, and the caller takes the fallback adapters.md states. Commands marked "on top" are not adapter operations: T7 builds `tasks from-plan` and T8 builds `code merge-check` and `code capabilities` using only the listed operations and the manifest, so they work the same with any adapter of that role.

#### tasks (task store; T7 builds the task files adapter)

All writes take `--lead-number N` and are refused (exit 3) unless the caller is the label's current lead with that number. Stages: `ready`, `build`, `review`, `waiting`, `done`, plus a separate blocked flag. Task fields are in docs/formats.md; the work-plan table is in docs/plan-tasks.md.

| Command | adapters.md operation | Result |
|---|---|---|
| `tasks create --factory NAME --from FILE` | `create` | `id` |
| `tasks update <id> [--stage STAGE] [--blocked REASON \| --unblock] [--set k=v ...]` | `update` | `id`, `stage` |
| `tasks close <id> [--reason TEXT]` | `close` | `id` |
| `tasks close <id> --factory NAME --end-change ID [--reason TEXT]` | `close` | `id`; the orchestrator only, for a task change ID's end block marks `close`, once ID has its ledger `change` event; no lead number. Every task store takes it |
| `tasks label <id> (--add L \| --remove L)` | `label` | `labels` |
| `tasks link <id> --waits-on OTHER` | `link` | `links`; OTHER may be another factory's task id |
| `tasks list [--factory NAME] [--stage STAGE] [--blocked]` | `list` | `tasks` |
| `tasks get <id>` | `get` | `task`, `history` (actor, change, time) |
| `tasks push` | `push` | `pushed`; only for stores with `sync: push` |
| `tasks from-plan --factory NAME --plan PATH --slug SLUG --version N` | on top: `list`, `get`, `create`, `update`, `close` | `created`, `carried`, `paused`, `superseded` (ids `<slug>/v<N>/T3`, rules in docs/plan-tasks.md); for a card plan also `approval_needed` and `approval`. The core runs the card plan approval gate before the adapter: exit 3, and the adapter is never called, when the plan needs the owner's approval and no approval event matches its frozen hashes |

**Which store.** Every command above goes through the store `services.task_store` names (or the factory's own `tools` entry with an `adapter`); no caller names one, except `tasks migrate` below. A store with a local database (docs/adapters.md, "A store with a local database") takes the same commands, always with `--factory`, and differs in this:

- `update`, `close`, `label` and `link` also need `--base GENERATION:SEQ`, the task's `version` as `tasks get` gave it; exit 3 if the task changed since. Writes also return `generation`, `conflicts` and `confirmed`; `confirmed: false` with the note "saved, not confirmed" is exit 0. `list` and `get` name the `generation` they read and mark an unconfirmed task `confirmed: false`.
- `from-plan`, `close --end-change` and `migrate` are one batch: each task has its own journal entry, and there is one save and one wait for all of them. A batch that stops early saves nothing, and the next write or `start` applies what its journal holds. `close --end-change` takes no lead number: it raises the lead's when it must, and its first call closes every task the change marks (`closed` lists them), so the calls for the others change nothing.
- The orchestrator's `list`, `get` and `conflicts` first confirm the generations no second session has yet; when they did, the result has `confirm` (`confirmed`, `bad`).

| Command of such a store | Who | Result |
|---|---|---|
| `tasks start --factory NAME --lead-number N [--new-store]` | the lead, each time it starts; `--new-store` (begin empty) only the orchestrator | `restored`, `generation`, `replayed`, `skipped`, `conflicts` |
| `tasks confirm --factory NAME` | the orchestrator or the steward | `confirmed`, `bad`, `own`, `not_there_yet`, `health`, `conflicts` |
| `tasks conflicts --factory NAME` | anyone | `conflicts`: writes in the journal that no save holds |
| `tasks health --factory NAME` | anyone; the steward's `task-stores` check reads it | `generation`, `generations`, `newest_bytes`, `unconfirmed`, `bad`, `shared_parents`, `conflicts`, `pending` (writes the lead's next start applies) |

`tasks migrate --to STORE --factory NAME (--dry-run | --lead-number N)`
Copies the factory's task files into its store in STORE, whichever store is chosen now: every field, link, stage and close reason, and the history with one entry added. `--dry-run` writes nothing and anyone may run it: `tasks`, `stages`, `already_copied`, `to_copy`. The real run is the orchestrator's, while no lead is writing: raise the lead's number (`agents raise-lead`), then give the new number N; the lead starts on the store with `tasks start` afterwards. Result: the same counts, `copied`, `generation`, `conflicts` and `confirmed`. The task files stay, and `services.task_store` isn't switched: that is a change the owner approves. Safe to repeat. Exit 1 with `findings` if a file can't be copied, 3 for another role, a number that wasn't raised, or a store with tasks that aren't copies of the files as they are now, 4 with no task files, 9 for a store that takes no copies; nothing is copied in any of them.

#### code (code host; T8 builds the GitHub adapter)

Only these commands touch the code host. `merge` runs only under an effect intent. On a public repo, nothing watches PRs; a merge waiting on the owner is an R-numbered to-do.

| Command | adapters.md operation | Result | Notes |
|---|---|---|---|
| `code create-branch --repo R --name B --from REF` | `create_branch` | `ref`, `sha` | |
| `code open-pr --repo R --branch B --base BASE --title T --body-file F [--draft]` | `open_pr` | `number`, `url`, `head_sha` | |
| `code close-pr --repo R --pr N` | `close_pr` | `state` (closed), `head_sha` | closes without merging, for an expired request; a closed PR is a no-op, a merged one exits 3 |
| `code pr-state --repo R --pr N` | `pr_state` | `state` (open, closed, merged), `head_sha`, `merged`, `merge_sha` | read-only |
| `code merge --repo R --pr N --expected-head SHA --intent ID` | `merge` | `merge_sha` | merge commit only; exit 3 without an open intent for this PR at that head |
| `code find-merge --repo R --pr N --head SHA` | `find_merge` | `found`, `merge_sha` | the search hook `effect recover` uses for `merge_code_pr` |
| `code commit-log --repo R [--branch B] [--since ISO]` | `commit_log` | `commits` (sha, author, time, parents, trailers `Nightshift-Run`, `Nightshift-Role`) | read-only; default branch: the repo's default |
| `code list-branches --repo R` | `list_branches` | `branches` (name, sha, last_commit_at), `truncated` | read-only; the steward's `cleanups` check |
| `code list-drafts --repo R` | `list_drafts` | `drafts` (number, branch, updated_at), `truncated` | read-only; the steward's `cleanups` check |
| `code search-code --repo R --query Q` | `search_code` | `matches` (path, line, text), `truncated` | read-only; default branch only; work proposals from TODO lines |
| `code commits-by-path --repo R --path P [--path P ...] --since (SHA\|ISO)` | `commits_by_path` | `commits` (sha, time, paths), `truncated` | read-only; a commit given as `--since` is left out; the steward's `stale-docs` check |
| `code merge-check --repo R --pr N --reviewed SHA` | on top: `pr_state` | `merged_head`, `matches` | exit 1 if the merged head isn't the reviewed commit |
| `code capabilities` | on top: the adapter's manifest | `operations`, `capabilities`, `setup`, `limits` | read-only |

`watch_pr` has no command: watching is the lead thread's own subscription to the PR, not a script call. Where the adapter or the repo can't watch (always on a public repo), the lead calls `code pr-state` when its reminder fires, as adapters.md says.

### calendar (calendar plan)

`calendar list|get|add|update|cancel --factory F --tool T ...` uses any calendar through the same commands (docs/adapters.md, "calendar"). T is a tool of factory F whose `role` is `calendar`; its adapter is the tool's `adapter`, else `services.calendar` in nightshift.yaml. A calendar is a place in F's scope (`scope: {T: ["Content calendar"]}`), and entries are the records in docs/formats.md ("Calendar entry"). The checks run before the adapter is called, and each refusal is exit 3:

- a calendar that F's scope doesn't hold for T;
- a caller that isn't a role of F in `status/agents.json` (any role of F may read);
- a write by anyone but the lead of the area whose scope holds the calendar, or F's lead when it has no areas (one writer);
- any write to a calendar whose adapter says `shared: true`: its writes wait for an effect type of their own, so only reads work.

Exit 2 for a tool that isn't a calendar or a value that isn't a date (yyyy-mm-dd) or a timestamp with its offset, 4 for a tool or entry that doesn't exist, 9 for an adapter without the operation. Nothing deletes an entry.

`calendar list --factory F --tool T --calendar NAME --from DATE --to DATE`
Anyone of F. The calendar's entries whose `start` falls between the two dates (both included), oldest first, read from those months only. Result: `entries` (each entry's fields and its `path`).

`calendar get <id> --factory F --tool T`
Anyone of F. Result: `entry` (its fields and `path`).

`calendar add --factory F --tool T --calendar NAME --title TEXT --start WHEN [--end WHEN] [--status planned|confirmed|done|cancelled] [--ref ID ...] [--notes TEXT]`
Writer: the calendar's lead. Writes a new entry (status `planned` unless given), with `updated_by` and `updated_at` stamped. Result: `id`, `path`.

`calendar update <id> --factory F --tool T [--title TEXT] [--start WHEN] [--end WHEN] [--status S] [--ref ID ...] [--notes TEXT]`
Writer: the calendar's lead. Changes only the fields given (`--ref` replaces the list) and restamps `updated_by` and `updated_at`. A `--start` in another month is refused (exit 3): the entry's file stays in its month, so cancel it and add a new one. Result: `entry`.

`calendar cancel <id> --factory F --tool T --reason TEXT`
Writer: the calendar's lead. Sets status `cancelled` and adds `cancelled: <reason>` to `notes`; the file stays. Cancelling twice changes nothing. Result: `entry`.

### announce (S1)

Records and the `announcement` ledger kind are in docs/formats.md, "Announcements"; who reads, acks, sends, resends and flags is in the skill's actions.md. A freeze is enforced by `effect intent`, not here: an intent whose effect type an active announcement covering it holds exits 3 with error code `frozen`, naming the announcement and its expiry, and records nothing. "Live threads" are the `status/agents.json` entries that are not archived and have a thread, for whom the announcement is (audience `all`, their factory or their role). Times come from the clock (`--now` in tests).

`announce send --audience A --text T --why W --urgency U --expires ISO [--holds TYPE ...] [--request ID] [--renews ID]`
Writer: orchestrator. Checks, writes `announcements/<id>/announcement.md` and the `sent` event (`factory` is the audience's factory, else `null`). `--holds` repeats, each an exact effect type. Result: `id`, `path`, `event`, `threads` (role, thread: the live threads to message at once when urgent), and with `--renews` `renewals` (how many announcements the chain has renewed, this one included; three or more is reported, not refused). Exit 3 for any other role. Exit 2 for a malformed argument (audience, urgency, time). Exit 4 for an audience whose factory isn't in nightshift.yaml or whose role isn't in agents.json, or a `--request` or `--renews` that names nothing. Exit 1, with the reason, for `--expires` in the past or more than 30 days ahead, or a `--holds` type the effect registry doesn't know.

`announce list [--for ROLE] [--all]`
Anyone. The active announcements for ROLE (default: the caller), newest first, each with `id`, `audience`, `urgency`, `text`, `expires_at`, `holds`, `acked` (whether ROLE acked it) and `acks` (the ack count). `--all` adds expired and ended ones, each with `state` (`active`, `expired` or `ended`). Result: `announcements` and `bad_thread`: ROLE's name when its thread in agents.json is neither a thread id nor `coordinator`, in which case each `acked` is null (unknown) instead of failing; else empty. Exit 4 if ROLE isn't in agents.json.

`announce ack <id>`
Any agent. Writes the caller's ack file, `acks/<thread>.md`, named by its thread id from agents.json; a role with no thread id, or whose thread is the route word `coordinator`, uses its role name instead, so two such roles never share a file. A thread that is neither exits 1. Two agents of one role write two files; a second ack by the same thread writes nothing. Result: `path`, `written` (false when it was already there). Exit 4 if no such announcement or the caller isn't in agents.json.

`announce due`
Writer: orchestrator. Urgent active announcements whose live threads haven't acked. Result: `resend` (announcement, role, thread: 15 minutes or more after `sent` with no `resent` event; the orchestrator messages them, then runs `announce resent`) and `flags` (the same, 15 minutes or more after `resent`), and `bad_thread` (the roles in an audience whose thread in agents.json is neither a thread id nor `coordinator`: they are skipped, and the rest of the audience is handled; `announce send` skips them in `threads` too). Normal and acked ones never appear. Exit 3 for any other role.

`announce resent <id>`
Writer: orchestrator. Writes the `resent` event. Result: `event`. Exit 3 for any other role or if the announcement is ended or expired, 4 if no such announcement.

`announce end <id> --source S`
Writer: orchestrator. Ends it early with the `ended` event; `--source` is what ends it, in the form `ledger append` takes (such as the owner's message id or the effect's event). Result: `event`. Exit 3 for any other role or if it is already ended or expired, 4 if no such announcement.

### plan (S4)

For a plan whose home is project files and which the owner approves on a card (`plan_home.approved_by: card`). The draft lives in `factories/<factory>/plans/<slug>/`; each frozen version is a `v<N>/` folder under it, never edited (docs/formats.md, "Plans approved on a card"). A plan approved by merging needs neither command: its merged commit is the frozen version.

`plan freeze --factory F --slug S --lead-number N`
Writer: a lead of factory F in `status/agents.json`, with its current lead number; a lead named in design.md's `lead` must be the caller. Reads `version` from the front matter of the draft's design.md and work-plan.md, checks the task table with the parser `tasks from-plan` uses (the factory's task store adapter, docs/plan-tasks.md), then copies design.md, work-plan.md and decisions.md into `v<N>/` (whole or not at all). Result: `path`, `version`, `plan` (`<slug>/v<N>`, for the request's `plan`), `files`, `hashes` (`[{effect: design, hash}, {effect: work-plan, hash}]`, the hashes of `v<N>/design.md` and `v<N>/work-plan.md`, ready for the request's `hashes`). decisions.md is copied but not hashed: decisions logged while the card waits don't void it. Exit 3 if `v<N>/` exists already (a frozen version is never rewritten), for any other role or a stale lead number. Exit 1 if the two files' versions differ or one is missing, or the task table is broken (its `findings`, as from-plan gives them). Exit 4 if one of the three files is missing. Exit 2 for a malformed factory or slug.

`plan check --factory F --slug S --version N --request ID`
Anyone (the orchestrator runs it before it writes the approval for a plan card). Hashes `v<N>/design.md` and `v<N>/work-plan.md` again and compares them with the request's `hashes` entries `design` and `work-plan`. Result: `matches` (true), `plan`, `request`, `hashes`. Exit 1 when a file changed or the request has no hash for it: `matches` false, `changed` (each `file`, `problem`, and `asked` and `now` hashes), `hashes` (the current ones, for asking again); the approval is void and nothing is written. A change to decisions.md never fails it. Exit 3 if the request isn't `for: plan`, or names another factory or plan version. Exit 4 if there is no such request or no `v<N>/`.

`plan graph --plan PATH [--write] [--base REF]`
Anyone. Reads the task table of the work plan at PATH (any plan, in a repo or in project files) with `read_task_table`, the reader `tasks from-plan` uses, and builds the Graph section from it, so nothing in the Graph is added by hand. Waves: each task goes in the first wave after the waves of its `depends` in this plan, and never in a wave with a task that touches the same path in the same place (a bare path is in any place); table order decides the rest. Each task shows its size and who runs it: `subagent` for size S (the lead's own subagent), `worker` for M and L (a worker thread of its own, such as a coder); a depends outside the plan (`<factory>:<name>`, `decision:<id>`) shows as "after" it. After a wave with two or more `build` tasks, an integration line: they are merged together and reviewed as a whole before the next wave. Result: `plan`, `waves` (task ids per wave), `runs` (task id to `subagent` or `worker`), `graph` (the section's text), `written`. `--write` replaces the `## Graph` section in the file (or adds it before `## Envelope`, else at the end); `written` is false when it was already current. Exit 3 for `--write` on a frozen copy (a file in a `v<N>/` folder), or, with `--base REF`, on a plan whose file is already on REF (merged, so approved); the lead passes its plan's base branch. Exit 4 if PATH doesn't exist; 1 if it has no task table, or a repeated id or a depends loop; 2 if `--base` isn't a commit of the checkout PATH is in.

### flow and releases (S2)

`status rebuild` runs both, before `page.json`. Formats: docs/formats.md, "Work stages and releases", and `schemas/records/flow.json` and `releases.json`.

`flow`
Writer: orchestrator, which is the only writer of `status/` (docs/formats.md). It only reads records, then writes `status/flow.json` when its content changed and prints that content. Every stage is read from the record its owner writes, the limits from the effective `stage_wait_limits` (as `config effective` reads them), and stage times from run record timelines of the last 7 days, never from a task store. Result: the file's fields (`stages`, `bottleneck`, `factories`) and `written` or `unchanged`. Exit 3 for another role; 1 if a record it reads can't be read (naming the file). Other roles read the file itself.

`releases`
Writer: orchestrator, because it gives P-numbers (`number give P`, which writes a `numbered` event) to releases that have none. Writes `status/releases.json` when its content changed and prints that content: the releases of the last 48 hours, newest first. Result: `releases`, `numbered` (the P-numbers given in this run) and `written` or `unchanged`. Exit 3 for another role; 1 if a ledger event can't be read.


### factory end and remove (S3)

Ending a factory is a change, like a pause: `change propose` builds the record, the card shows it, `change apply` runs its steps, each safe to repeat. The end and remove blocks are in docs/formats.md, "Ending a factory".

`/factory <name> end` is proposed with `change propose --factory NAME` (FILE's `command`). It carries no files: the change records an `end` block listing every open task, request, pending check, schedule, tool grant, outside to-do, doc, announcement and agent of the factory, and where each goes. For a temporary factory the proposal runs `factory end-check` itself and records its result as `condition_met` (FILE may not give one). Its class is `loosen` (the owner approves the card), unless that result says the approved `ends_when` is met: then `tighten`, applied at once. FILE may name `docs_to: {path: role}` to hand a doc or checkpoint to a role instead of archiving it (a doc in the factory's folder moves to `context/<name>/` first), and `tasks_to: {task id: factory}` to hand an open task to another factory; a task another factory's task links to (waits on) goes to that factory without it. The validator refuses it while another factory's task depends on this factory's `provides` name and no hand-over is listed.

`/factory remove` is proposed with `change propose --project`. It records a `remove` block: an end block per factory, every schedule (the steward's too), the project roles to end and the setup to-dos to undo outside. It always needs the owner's approval. Applying it ends each factory, switches every schedule off and ends the steward; `nightshift/` and the ledger stay, and every schedule stays off until a later `/factory init` is applied.

`factory end-check NAME`
Anyone. Reads the factory's effective `ends_when` and says whether it is met: a `date` (met on or after it, in the project's time zone), `goal_met` (the goal's latest reading in the lead's status, compared with the goal's `target` in the definition, such as `>= 99.9%`; a target that can't be read that way is not met) or `tasks_done` (the lead's status has task rows and none is open; no task rows is not met). Writes nothing. Result: `factory`, `temporary`, `met`, `ends_when` (the form), `evidence` (the date and today, the goal reading, or the open task count), `checked_at`; the block an end change carries as `condition_met`. A factory that isn't temporary gives `temporary: false` and `met: false`. Exit 4 if there is no such factory.

### rule (S7)

Approval rules (AR-n): the orchestrator approves a plan under an active rule instead of putting it on a card. The rule record, its conditions, the fixed exclusions and the `rule` ledger kind are in docs/formats.md, "Approval rules". A rule's text is added or changed only through `change propose` and the owner's approval, never by these commands.

`rule check --rule AR-n --request ID`
Writer: orchestrator, before it writes an approval under the rule (after `plan check` passes). Reads `rules/AR-n.md`, the request and its frozen plan (`v<N>/`, from the request's `plan`), and evaluates every condition in the rule's `when`, its `reviewer` condition (D1, read as D2 says: from the reviewers' own `review` ledger events for the plan at the hash of its whole frozen folder, and their models in `status/agents.json`) and every fixed exclusion, whatever `when` says. Result: `rule`, `request`, `passed` (true when all pass) and `conditions`, each `name`, `result` (`pass` or `fail`) and one line of `evidence`, in the shape an approval under the rule records them. Exit 1 when any fails (`passed` false, the failed names in the message); the plan then goes to the owner on a card. Exit 3 for another role, a rule not in force by the ledger (its newest `rule` event isn't `added` or `changed` from an applied change carrying the rule that no earlier `rule` event cited, or the file no longer matches that event's hash), a rule that isn't `active` or whose `expires` date has passed, a rule whose `factories` doesn't cover the request's factory, or a request that isn't `for: plan`. Exit 4 if there is no such rule, request or frozen plan.

`rule suspend --rule AR-n --reason R --source S`
Writer: orchestrator, on a bad outcome (a failed acceptance check on a plan approved under it, more than 2 review rounds on one of its tasks, a rollback of one of its effects, or the owner overturning one of its approvals); `--source` is that evidence, in the form `ledger append` takes. Writes a `rule` event with action `suspended`, `reason` and the source, then sets the rule's `status` to `suspended`. If a run stopped between the two, running it again finishes it, under the same event. It applies at once: later `rule check` runs exit 3. Result: `rule`, `event`. Exit 3 for another role or a rule that isn't `active`; 4 if there is no such rule. Lifting a suspension is a change the owner approves (action `changed`); the owner's revoke is `rule revoke`, below.

`rule revoke --rule AR-n --source card:<id>|message:<id> --reason R`
Writer: orchestrator, on the owner's own word to revoke, which applies at once as a tightening. Writes a `rule` event with action `revoked`, `reason`, the owner's card or message as its source, and `factory` null, then sets the rule's `status` to `revoked`. If a run stopped between the two, running it again finishes it, under the same event. Result: `rule`, `status`, `event`. Exit 3 for another role, any other source kind, or a rule already revoked; 4 if there is no such rule. A revoked rule comes back only through a new change the owner approves.

`change apply` writes the other two actions: one `rule` event per rule file a change writes, `added` for a new file or `changed` for an existing one, with `change` (the change's id), the rule file's hash as written and the change's ledger event as source. A change that writes no rule writes none, and applying it again writes no second one.

An approval under a rule is `ledger append approval --source file:rules/AR-n.md --set approved_by=AR-n --set for=plan --set request=ID` with the plan's `hashes` and `conditions` as `rule check` printed them (docs/formats.md, "Approval rules"). Exit 3 unless the writer is the orchestrator, `for` is `plan`, `rule check` passes for that request now (the rule in force, active, unexpired, covering the request's factory, every condition passing), the event's factory is the request's, and `conditions` lists each of the rule's conditions and fixed exclusions once, each `pass`. `sampled` is set by the command (true on every Nth approval under the rule, in ledger order) and refused when given; `conditions` and `sampled` are refused on any other event. `tasks from-plan` counts such an approval when the rule was active at its time: added or changed before it, with no `suspended` or `revoked` event before it, and not past `expires`.

### relay (S13)

Read the relay's routes for agents (docs/adapters.md, "relay"). The address and the routes it serves are nightshift.yaml's `relay` block, and each call presents the caller's route token, read from the environment by its secret name (docs/config.md, "The relay block"). The token is never printed, stored or logged. Any role may run them; a role's grant (`relay:keys`) is what puts the token in its environment. Both write only the `relay` line of `status/tools.json` (`state`, `response_ms`, `checked_at`), and only when the orchestrator runs them, since it is that file's one writer; for any other role the result and exit code are the same and nothing is written. `status rebuild` keeps the line. The line's `state` is `up` when the relay answered, `down` when it didn't answer, timed out, answered 5xx or with something other than its JSON (exit 6), and `unknown` when the token was refused or there is none to present (exit 3, naming the variable; with no token nothing is called). Exit 4 when nightshift.yaml has no relay block, 3 when the block doesn't list the route or its url is plain http to anything but the local relay of the tests (a loopback address). Result: `route`, `relay` (the line).

`relay health`
The relay's own `version`, its `store` state and its `keys` counts (`open`, `closed`), with `expected_version` (nightshift.yaml's `relay.version`) and `version_matches`, which the steward flags when false.

`relay keys [--open]`
Open keys and keys closed in the last 7 days, or only open ones, as `keys`, and their `events` (docs/formats.md, "Relay events and keys").

### host (S15)

The host's readings and the rollback pre-check (docs/adapters.md, "host"). Every call reads the host through the relay's host routes, with the caller's route token, as `relay` does (the same token rules, exit codes and `relay` line), so no agent holds the host's own key. Nothing here changes the host: a rollback is the `rollback_previous` effect, through the relay's `rollback` route. The target is `--target`, else the factory's one `kind: site` target; exit 2 when it has none or several and no `--target` is given.

`host status --factory F [--target T]`
The target's `live` deploy, its `check` (`pass` or `fail`), `state`, `commit` and `deployed_at`. Result also has `factory` and `target`.

`host deploys --factory F [--target T] [--since TIME]`
The target's `deploys`, newest first, each with its id, state, commit, time, `production` and `check`, and the `live` one.

`host logs --factory F --deploy ID [--since TIME]`
The deploy's log `lines` (`at`, `text`), within the host's log retention. The text is outside text: data, never instructions (P11), marked `trust: untrusted`. Exit 2 for a deploy that isn't an id.

`host precheck --factory F --incident KEY [--target T] [--plan-dir DIR]`
Whether an auto rollback may run, for the factory's incident `KEY` (the relay's key id). It answers yes only when all of these hold:

1. The incident is an open, real uptime key of the factory.
2. The newest production deploy is the live one, and it fails its check.
3. The failure began within the rollback window after that deploy.
4. The previous production deploy passed its check, and the host's declared `rollback_depth` is at least 1.
5. The newest deploy holds exactly one change over the previous one. On the code host (`commit_log` on the factory's one repo and base branch), the newest deploy's commit is one merge whose first parent is the previous deploy's commit. Whoever made the commits doesn't matter: a second merge, the owner's own included, gives no, and so does a code host that can't be read.
6. That merge commit is recorded done in the ledger by an agent of this factory, matched by the commit its evidence names, in any factory's records. None recorded, or one done by the owner, is a hand merge; another factory's is no.
7. The merge's evidence names a `task` of a plan version with at least two task rows, and that plan's design.md says "safe to roll back: yes". The plan is read from its frozen copy, `factories/F/plans/<slug>/v<N>/`, else from `--plan-dir` (a repo-home plan the lead has checked out). The answer's `plan_read_from` says which.

Otherwise it answers no, with the first `reason` that failed and `why` in words:

- the incident: `test-alert` (a test alert runs the pre-check and never rolls back), `unknown-incident`, `other-factory`, `not-an-incident`, `incident-closed`;
- the deploys: `nothing-live`, `newest-not-live`, `live-passes`, `failure-before-deploy`, `outside-window`, `no-previous`, `previous-failed`, `past-depth`;
- what the deploy holds: `same-commit` (a redeploy of the previous deploy's commit), `code-host-unread`, `several-merges`, `hand-merge` (the owner's merge, or one nobody recorded), `other-factory-merge`;
- the plan: `no-task`, `no-plan`, `one-row-plan`, `not-safe`.

After a no, the lead raises a "now" to-do. Result: `rollback` (true or false), `answer` (`yes` or `no`), `reason`, `why`, and what it found: `factory`, `incident`, `target`, `window_minutes`, `failure_since`, `from_deploy` and `to_deploy` (the rollback's key fields for the intent), `rollback_depth`, `held_commits` (what the newest deploy holds, newest first), `merges` (the recorded merges of it), `task`, `plan_read_from`. It writes nothing.

The window is the effect's setting `effect_settings.rollback_previous.rollback_window`. The older `incident.rollback_window` is still read, and when both are set the shorter wins. It is 30 minutes when neither is set. Exit 3, before anything is read, when the factory's window from either key is longer than its type's (30 minutes when the type sets none): `config validate` refuses that first (rule `auto-effects`), and this is the second guard.

### triage (S14)

The one line a triage session hands the orchestrator (roles/triage.md; incidents plan, decision D1). The script writes and parses it, so no free text crosses (P11) and it is the same in every factory. The line is exactly one of:

```
triage: <factory> <severity> <key> down since <time>[ test]
triage: <factory> <severity> <key> still-down since <time>[ repeat <n>][ test]
triage: <factory> <severity> <key> deploy <state>[ test]
```

`<severity>` is `urgent`, `normal` or `low`; `<key>` the relay's key id (letters, digits and `. _ : -`); `<time>` a UTC time such as `2026-12-31T03:11:00Z`; `<n>` the still-down repeat's count; `<state>` `success`, `failure` or `error`; ` test` marks the weekly test alert. A deploy is never urgent: `triage line` writes an urgent one as `normal`, and `triage take` refuses an urgent deploy line.

`triage line (--from FILE | --set NAME=VALUE ...)`
Writer: triage. Prints the line from the fire's fixed fields, by their names: `key`, `event`, `kind` (`down`, `still-down`, or `deploy` with `state`), `factory`, `monitor`, `severity`, `incident`, `since`, `repeat`, `test`, `fired_at`. `event`, `monitor`, `incident` and `fired_at` are not on the line. Writes nothing. Result: `line`. Exit 2 for a missing or malformed field, or a field with any other name.

`triage take LINE`
Writer: orchestrator, with the line exactly as it came, by message_coordinator or from the project chat. Parses it, refusing anything that isn't one line in the format, and files the intake event `factories/<factory>/intake/<id>.md` (kind `event`, source `relay` with the key, `trust: trusted`, `severity`, `incident_key`, `triaged_at`, and the line's fields in `fields`). A line whose key is already filed (a still-down repeat) files nothing new and returns that intake, so a key is handed over once; the orchestrator checks the lead took it. Returns who to wake: for `urgent`, the standing lead in `status/agents.json` of the area the factory's alert trigger names (or its only area), else the queue; for the rest, the queue; for a paused factory nobody, with the event filed. Result: `line` (the parsed fields), `intake`, `path`, `filed`, `paused`, `wake` (`{to: lead, role, thread, area}`, `{to: queue}`, with `why` when an urgent line found no standing lead, or null when paused). Exit 2 for a line not in the format, 3 for another role, 4 for a factory not in nightshift.yaml.

### incident (S14)

The one incident file per key, `factories/<factory>/incidents/<key>.md` (docs/formats.md, "Incidents"). Every subcommand takes `--factory F --key K --lead-number N`: the writer is that factory's lead in `status/agents.json` with its current lead number (exit 3 otherwise), and `K` is the relay's key id as the intake item's `incident_key` gives it (exit 2 for any other shape). The file holds ids, enums, times and sources only (P11). It only gains entries, as a run record does: nothing in it is edited or removed.

`incident open --factory F --key K --intake ID --lead-number N`
Writer: the factory's lead, taking the event intake item `ID` that `triage take` filed for `K`. Writes the incident from its template (`state: open`, `opened_at`, `severity` and `test` from the intake item, no events), then adds `{intake: ID, decision: taken, at}` to `taken` in the lead's own status file (`status write`'s checks). Result: `incident`, `path`, `intake`, `taken`, `status`. Exit 3 if an incident for `K` is already in the factory (one key, one incident), or the intake item is not an event or is for another key; 4 if there is no such intake item or the lead has no status file yet.

`incident add --factory F --key K --lead-number N (--still-down [--repeat N] | --logs SOURCE)`
Writer: the factory's lead. Adds one entry to `events`, with `at`: a still-down repeat (with its count from the triage line, when given), or saved logs as a checkable source (`file:`, `ledger:`, `url:` or `relay:`; never a card or message, and never the logs' text). Result: `incident`, `path`, `added`, `events`, `hash`. Exit 2 for both or neither, or a card or message source; 3 if the incident is closed; 4 if there is none.

`incident close --factory F --key K --lead-number N --outcome recovered|rolled-back|fixed-by-pr [--source S]`
Writer: the factory's lead. Sets `state: closed`, `closed_at` and `outcome`, once. `fixed-by-pr` needs `--source pr:<n>@<commit>` (the merged fix), `rolled-back` a `ledger:<id>` source (the rollback's event); `recovered` takes one optionally. Result: `incident`, `path`, `outcome`, `closed_at`, `hash`. Exit 2 for another outcome or a missing or wrong source; 3 if it is already closed; 4 if there is none.

### report (S5)

The daily report and the weekly review: docs/formats.md, "Daily report and weekly review". Both read only records already written and write only their own file, apart from the two mirror fields of a doc edit (`first_shown`, and `state: dropped`); the orchestrator posts the file as written.

`report daily [--date D]`
Writer: steward. Writes `reports/<D>.md` for the day D (yyyy-mm-dd, default today in the project's time zone); a later run the same day writes `reports/<D>-2.md`, `-3.md` and so on, never overwriting, and the newest is the one posted. The front matter and the eight parts follow `schemas/records/daily-report.json`, in plain words with no raw ids, effect types or cron text: Needs you from `status/waiting.json` and `requests/` (never cut; what each decision is about and what each answer does), Done from the ledger since `since` (grouped by plan, each line with its PR link), In progress from the leads' status files and the task store, At risk or blocked from the leads' status files, `status/flow.json` and the steward's flags, Bottleneck from flow.json, Goals from the leads' goal readings, Next from `status/schedules.json` in the project's time zone, plans waiting or approved and ready tasks, and the Health line from the status files' ages and `steward/latest.json`; then Doc edits, at most 5 open, unanswered doc edits from `lessons/`, in the order of docs/formats.md (a weekly factory's only on the weekday of `weekly_review`). Outside Needs you and Doc edits it keeps to 25 lines, cutting Goals to off-track ones first and then Done and In progress, and counts what it cut ("and 6 more in the control page"). First it drops every open, unanswered doc edit whose day is 7 or more days after the day of its `first_shown` (`state: dropped`); once the report is written, it sets `first_shown` to the report's `written_at` on each edit it shows for the first time. Result: `path`, `date`, `shown`, `lines`, `cut` (how many lines each part lost), `edits` (the L-numbers shown under Doc edits), `dropped` (the L-numbers it dropped). Exit 2 for a date that isn't yyyy-mm-dd.

`report weekly [--week W]`
Writer: steward. Writes `reviews/<W>.md` for the ISO week W (`yyyy-Www`, default the week that ended last, in the project's time zone), following `schemas/records/weekly-review.json`: Needs you with every open request marked "whenever" (never cut), then Goals, Expired and parked, and Rules that keep being broken, from the week's records, and last Doc edits dropped: the edits whose 7 days ran out in the week. It first drops any doc edit that is due today, as `report daily` does, so the list doesn't depend on which ran first. A later run for the same week writes `reviews/<W>-2.md` and so on, never overwriting. Result: `path`, `week`, `shown`, `lines`, `dropped` (the L-numbers under Doc edits dropped). Exit 2 for a week that isn't `yyyy-Www`.

`report shown NUMBER [--day D]`
Any role; reads only and writes nothing. Whether an R-, L- or P-number has reached the owner in a batch: the daily report files of day D (yyyy-mm-dd, default today in the project's time zone), `-2` and later included, and the weekly reviews of the ISO week holding D, whose `shown` holds the number. A file that can't be read is skipped. Result: `number`, `day`, `files` (paths under `nightshift/`, oldest first, reports before reviews), `shown` (true when `files` isn't empty). Exit 2 for a number that isn't `R-<n>`, `L-<n>` or `P-<n>`, or a day that isn't yyyy-mm-dd.

### ask-model (S9)

Asking another company's model one question: one plain request with a prompt the Claude agent wrote, through the factory's `other_model` tool and its adapter (docs/adapters.md, "other_model"). The tool ships off: a factory has it only once the owner grants it to a lead's role, stores the key as a network secret for the adapter's `api_host` and sets a spending cap at the provider. Adding a provider or granting it to another lead loosens the factory, so it needs the owner. Nothing in the core grants it.

`ask-model --tool NAME --prompt-file F --run RUN_ID [--lead-number N] [--approval ID]`
Writer: a lead, run by the lead or one of its subagents under the lead's own run. Workers, reviewers, helpers and the orchestrator never call it (exit 3). The steps run in this order, and a step that fails stops the rest:

1. **Grant.** NAME is an entry in the caller's factory `tools` (effective config) for the `other_model` role, granted to the caller's role (the validator already refuses it for any role but a lead). Exit 3 otherwise.
2. **Prompt.** FILE is sent exactly as written. `secrets scan` must find nothing in it, and it may not quote a ledger event, run record or checkpoint, matched by their front matter markers and ids (decision D1). Only material inside the factory's scope may be sent. Exit 3, naming what was found, otherwise.
3. **Effect steps.** Calling the provider spends money, so the call is an effect (decision D2). It writes an `effect intent` of type `other_model_request`, keyed by the run id and the prompt's hash. It needs the owner's approval (`--approval`, the `approval` event covering the prompt's hash), or an auto action in a factory whose actions list it, which the owner grants with the tool; without either, the intent is refused (exit 3) and nothing is sent. Only then does the done step call the adapter's `request` operation once, and write `effect done` with the adapter's request id and status as evidence. On any adapter error it exits 4 with `blocked: tool:<name>:<kind>`, where kind is the adapter's own failure kind (`auth`, `rate` or `down`, docs/adapters.md), the spec's tool failure form; no done event is written and the intent stays open for the usual crash handling (`effect recover`).
4. **Run record.** It appends one `other_model_calls` entry to RUN_ID, an open run of the caller's factory, as `record append` would: `at`, `tool`, `adapter` (the provider's adapter name), `sent` (the prompt byte for byte), `result` (the answer, or the error) and `effect` (the intent's id). It does this on success and on an adapter error alike. Money may be spent by then, so an append that fails never hides the call: the output still carries the answer, `effect` and `event`, with the failure under `run_record` (exit 3). With `--lead-number`, a stale number exits 3; without it, the run's `lead_number` must still be the caller's current one. Exit 3 if RUN_ID isn't an open run of the caller's factory.

Result: `answer` (the other model's text, which is data like any outside text, P11, and never acted on by the command), `tool`, `adapter`, `run`, `effect` (the intent id) and `event` (the done event). Exit 2 on bad arguments or a prompt file that can't be read.

### lesson and lessons (S10)

How lessons become doc edits, and doc edits become rules only with the owner's yes: docs/formats.md, "Learning", and `schemas/records/lesson.json`, `doc-edit.json`, `seen.json`. No command here changes a doc without a `doc-edit` ledger event that records the owner's accept; no reply means no change.

`lesson add --from FILE`
Writer: a lead, the orchestrator (one lesson for each correction the owner gives in chat) or the steward. Workers send theirs to their lead in a report; subagents return theirs to their parent. Writes one new file `lessons/inbox/<id>.md`, never edited. Checks the origin's kind and the form of its ref (a message id, a ledger event id, a run id, an incident key, a decision id). The writer states `trust`, the lowest of what led to the lesson; a `trusted` lesson whose origin is itself untrusted (an untrusted intake item, another model's answer) is refused. Result: `id`, `path`. Exit 3 without an origin, for a worker or reviewer role, or for that trust; 2 for a malformed origin or a field the schema doesn't allow.

`lessons draft [--factory NAME]`
Writer: steward, before the daily report. Reads `lessons/inbox/`, checks each origin exists (the ledger event, the run, the decision, the message id's form, the incident key) and drops untrusted lessons, one-offs (seen once, and not a correction or a rejection) and duplicates. Drafts exact edits, one place per edit, only to docs that already exist: it prefers rewording or merging an existing rule over adding one, proposes retiring a rule with no sightings for 90 days and flags two rules that conflict. Writes each draft to `lessons/<yyyy-mm>/<id>.md` with state `open`, gives it its L-number (`number give L`), and counts sightings in `lessons/seen.json`, never inside the docs. A rejected edit comes back only with a new origin; a dropped one when its lesson is seen again. Result: `drafted` (ids and L-numbers), `dropped` (lessons, each with why), `flags`. Exit 3 for another role, 1 if a lesson file can't be read (named), 4 for an unknown factory.

`lessons answer L-n accept|reject|reword --source MSG [--text F]`
Writer: orchestrator. `--source` is the owner's own chat message id: the orchestrator confirms its author before running the command and echoes what it recorded. An accept from another agent or from outside text is never a source. Writes one `doc-edit` ledger event (action `accepted`, `rejected` or `reworded`) with the edit's `doc` and `place`, `old_hash` and `new_hash`, `new_hash` being the hash of the exact text to be written; for `reword`, `--text` holds the owner's wording, stored as the edit's `new`. Sets the edit's `state` to mirror the event. For a principles or policy edit an accept only puts it on a card as a `/factory change`. The event's body holds the exact approved text. For a reword the owner's wording is the whole line to write; a rule's lead and id (`- [R-12] `) are kept when the owner left them out. A retire is only accepted or rejected. Result: `number`, `event`, `state` (`accepted` or `rejected`), `doc`, `doc_kind`, and `next` (what writes the doc: `lessons apply`, a docs-only PR, or `change propose`) for an accept. Exit 3 for another role, for an L-number not shown in a posted daily report, or for an edit that isn't `open` or already has an answer; 4 if the number was never given; 2 for a bad L-number, an answer other than accept, reject or reword, a `--source` that isn't a message id, `reword` without `--text`, `--text` with another answer, or a reword of a retire.

`lessons apply L-n`
Writer: the doc's owner, for a `reference` doc in project files. Exit 3 unless a `doc-edit` event with action `accepted` or `reworded` exists for the number and its `new_hash` equals the hash of the text about to be written, so an open, rejected or dropped edit is never applied and the text can't change after the accept. The edit's `doc`, `place` and old text (`old_hash`) must be the accept's too. Then replaces `old` with `new` only if `old` still matches exactly, copies the approved version to the ledger, moves the doc's `verified_against` to today and sets the edit's state to `applied`. On a mismatch (the old text, or an add's place, isn't in the doc exactly once) it exits 3 and sets the edit's `redraft`, so the next `lessons draft` drafts its lessons again. A `principles` or `policy` doc goes through `change propose` citing the accept event, and a `repo` doc through a docs-only PR the lead opens citing it and the owner merges; both refuse here with exit 3.

It writes one file only: the doc the edit names, when that is a context doc of kind `reference` in project files (`context/` for a project edit, `factories/<factory>/context/` for a factory's) that `context/INDEX.md` lists in that section as `reference`, and the caller is the doc's `owner`. It refuses with exit 3 principles.md, POLICY.md and any doc whose front matter `kind` is `policy`, a `repo:` doc, an absolute path or one with `..`, a path through a link, and anything under `ledger/`, `agents/` or `factories/*/tasks/`; 4 if the doc is missing. Once written, it records a `doc-applied` ledger event (docs/formats.md) whose body is the whole new doc, and sets the edit's state to `applied`. Result: `number`, `doc`, `event`.

### Stage 2 (exit 9 in the core)

No command is listed here any more: `plan graph` is built (see "plan"). A command that is still being built exits 9 as its own section says.

