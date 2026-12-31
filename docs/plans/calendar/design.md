---
plan: calendar
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Calendar service role, with a files provider first

## Goal and why

Serves G1, and S12 (the content factory type) depends on it. The owner's answer for S12's calendar: "Content calendar or any type of calendar - keep functionality of multiple providers (start with basic - local db maybe) later we can add notion or gcal etc". So the calendar is a generic service role with one interface, for any kind of calendar (content, releases, reviews), not only content. It starts with one basic provider built into the core. Notion, Google Calendar and others come later as adapters, each its own plan.

## Scope

- A new service role `calendar`: its operations, entry record and manifest schema.
- The first adapter, `files`: one record file per entry in project files.
- `ns.py calendar ...` commands, so agents use any calendar through the same commands.
- Docs and the CHANGELOG entry.

## Out of scope

- Any outside provider (Notion, Google Calendar and others). Each is a later plan the owner approves, with its own adapter and, for a calendar other people see, an effect type for its writes (D2).
- Showing calendar entries in the daily report or on the control page (a later plan, once a factory uses one).
- The content factory type itself (plan content-type, S12).

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### Where entries are stored (D1)

| Option | Works on the project files mount | Two writers | Readable without code | Verdict |
|---|---|---|---|---|
| A local database file (such as SQLite) | No: an earlier test found a database that needs fsync fails on this mount | Locks don't hold across sessions | No | Rejected |
| One JSON file per calendar | Yes | Last write wins, so one writer's entry can be lost | Yes | Rejected |
| One record file per entry (the `files` task store's layout) | Yes | Each write is a new or replaced file of its own; one writer per calendar | Yes, like every other record | Chosen |

### The role

docs/adapters.md gains a `calendar` section, and `schemas/config/common.schema.json` `service_role` gains `calendar` (a minor version: formats only gain values).

| Operation | In | Out | If missing |
|---|---|---|---|
| `list` | calendar, from date, to date | entries, oldest first | required |
| `get` | entry id | the entry | required |
| `add` | calendar, entry fields, actor | entry id | required |
| `update` | entry id, fields, actor | the entry | required |
| `cancel` | entry id, reason, actor | the entry, status cancelled | required |

An entry (`schemas/records/calendar-entry.json`, template `templates/records/calendar-entry.md`): `id`, `calendar`, `title`, `start` (a date, or a timestamp with its offset), `end` (optional, same form), `status` (`planned`, `confirmed`, `done` or `cancelled`), `refs` (task ids, intake ids or request ids it belongs to), `notes`, `updated_by` (the role) and `updated_at`. Nothing is ever deleted: cancelling sets the status, so the record shows what was planned.

Manifest capabilities (`schemas/adapters/calendar.schema.json`): `lives_in` (`project_files` or `outside`), `shared` (true when people outside the project see or change it), `timezones` (true when it stores offsets as given) and `reached_via` (`files` or `api`).

Writes to a calendar with `shared: false` are internal writes, like the task store's: no approval and no effect intent. A calendar with `shared: true` is a shared write, which the owner approves (Nov 24 decision: shared writes always need approval). Its adapter's plan adds an effect type for those writes, and until it exists `ns.py calendar` refuses writes to a shared calendar (exit 3) (D2).

### The files adapter

`adapters/calendar/files/`: `adapter.yaml` (`lives_in: project_files`, `shared: false`, `timezones: true`, `reached_via: files`) and `adapter.py`. A calendar belongs to the factory whose scope names it, so each entry is `factories/<factory>/calendars/<calendar folder>/<yyyy-mm>/<id>.md` under the nightshift folder, next to the factory's other files, written through the core's record writer. Two factories that name the same calendar have two calendars; one factory's dates reach another only through a hand-off, as any work does. The calendar folder is the name lowercased, with each run of characters other than a-z and 0-9 turned into one hyphen and hyphens trimmed from the ends ("Content calendar" becomes `content-calendar`). The config validator refuses two calendar names in one factory that give the same folder. Ids come from the core's id function. `list` reads the months between the two dates. docs/formats.md lists the record, its path, writer and schema.

### Commands

`ns.py calendar list|get|add|update|cancel --tool NAME ...` resolves the tool to its role and adapter, as the task store's commands do. A calendar is a place in the factory's scope (`calendar: ["Content calendar"]`, docs/config.md), so a write outside the caller's scope exits 3. Only the lead of the area whose scope holds the calendar writes to it (one writer, D3); any role in that factory may read, and no other factory's role reads or writes it. docs/cli.md describes the commands, in the task that builds them (type principle D2). docs/config.md already names a calendar as a place in scope and needs no change.

### Order with other running work

docs/cli.md and ns.py are also changed by held PRs 128, 145 and 150: whichever merges second merges the base in first, with trailers. T1 and T2 run in order; T3 waits for T2.

## Effects

Each task's code PR is `merge_code_pr`, a task of this plan once the owner approves it. The commands write only project files through the `files` adapter: no outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. docs/adapters.md, the manifest schema with an example manifest checked by tests/config/test_schemas.py, the entry schema and template, docs/formats.md's record list and `service_role` describe the role; the template has a filled example that validates. Tested.
2. The files adapter adds, gets, updates, cancels and lists entries across a month boundary; nothing is deleted; two calendars in one factory, and calendars of the same name in two factories, don't mix; a name becomes its folder by the rule above, and two names giving one folder are refused. Tested.
3. `ns.py calendar` refuses a write outside the caller's scope, a write by a role that isn't the calendar's lead, and any write to a calendar whose adapter is `shared: true` (exit 3); any role of the factory can read. Tested.
4. Generic: no vendor, tool or factory name in code, schemas or tests; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The project runs on 0.1.0 until a new version is approved, and no factory uses a calendar until one names it.

- Two sessions write the same calendar at once. Mitigation: one writer per calendar (D3), and each entry is its own file.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 to D3 are minor and settled; the choice of the first outside provider is the owner's, later.
