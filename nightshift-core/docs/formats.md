# Record formats (core)

This file says how nightshift's records are written and where each one lives. The JSON schemas in `schemas/records/` are the authority for fields; this page explains them and does not repeat every field. Each record's format follows the spec's appendix ("Appendix: formats, registry and tables", record formats and status files).

Only the records the core writes are here. Stage-2 records (announcement, ack, lesson, doc edit, incident, daily report, weekly review, `flow.json`, `releases.json`, `lessons/seen.json`) are added by the stage-2 items that need them.

## How a record is stored

- **Records are markdown files with front matter.** The fields go in a front matter block between two `---` lines at the top. Free text, such as a request's longer explanation, a ledger event's copy of approved files or a role file's instructions, goes in the body below it. Records stay plain text that a person or agent can write by hand, and `ns.py` writes them the same way.
- **Status files are JSON.** `status.json` and everything in `status/` are plain JSON objects with the same field rules.
- **Front matter uses a small YAML subset, so `ns.py` can parse it with the Python standard library.** Allowed: `key: value` lines; scalars (strings, integers, decimals, `true`, `false`, `null`); flow lists `[a, b]`; block lists (`- item`); and nested maps, including list items that are maps, indented by two spaces. Quote a string that contains `:`, `#`, or starts with `[`, `{`, `-` or a digit. Not allowed: anchors, tags, multi-line strings (`|`, `>`), or a key on two lines. Anything longer goes in the body.
- **Field names are `snake_case`. Enum values are lower-case words with hyphens**, such as `done-by-owner`.

## Fields every record has

| Field | Meaning |
|---|---|
| `skill` | The core skill version that wrote the record, `major.minor.patch`. |
| `written_at` | When the file was written: ISO 8601 with seconds and an explicit offset or `Z`. Status files use it to show their age. |

Shared types are defined once in `schemas/records/common.json` and referenced from the other schemas:

- **id**: role, time to the second and four random characters, such as `dev-lead-20261230T031207-k3fq`. `ns.py` makes it, puts it in the file name and refuses to overwrite an existing file. Ids need no coordination between agents.
- **hash**: sha256 over normalized bytes, 64 lower-case hex characters (one function, in `hashing.py`). People see its first 4 characters, such as `4f2c`.
- **typed numbers**: `R-<n>` for requests and to-dos. `L-` (doc edits) and `P-` (releases) come with stage 2. A number is given once, in an `asked` ledger event, and never reused. The number lives in that event, never in the request file.
- **task id**: `<slug>/v<N>/T<n>` for plan tasks, with `.n` for a split (`pricing-toggle/v2/T3.1`).
- **source**: something anyone can open again to check a claim: a decision card id, a chat message id, a PR number with a commit, an earlier ledger event, or a project file.
- **short**: a one-line label of about 28 characters (at most 40) for lists, written by whoever writes the record.
- **owner**: the person the project belongs to. Enum values say `owner`, not a name, so the formats work for any project. The spec's event for a step the owner does by hand is `done-by-owner` here.

## Versions

- Within a major version, formats only gain fields. Every schema allows fields it doesn't list, so an older reader accepts a newer file, and a reader passes unknown fields through untouched.
- A new enum value, such as a stage-2 ledger kind (`rule`, `doc-edit`, `announcement`), is added by the item that needs it, in a minor version. A reader that meets a kind it doesn't know reports it and leaves the file alone.
- Removing or renaming a field, or changing its meaning, needs a new major version (a new skill name, as the spec says).

## The records

The writer column follows the spec's one-writer-per-file table. Paths are relative to the project's `nightshift/` folder.

| Record | Path | Writer | Schema |
|---|---|---|---|
| Request | `requests/<id>.md` | the agent that asks | `request.json` |
| Change | `factories/<name>/changes/<id>.md`, or `changes/<id>.md` for a project-level change | the orchestrator; the validator thread fills `validator` | `change.json` |
| Intake item (and hand-off) | `factories/<name>/intake/<id>.md` | whoever files it: the orchestrator, or the steward for proposals | `intake.json` |
| Ledger event | `ledger/<yyyy-mm>/<id>.md` | whoever the event is about (below) | `ledger-event.json` |
| Run record | `factories/<name>/runs/<yyyy-mm>/<run-id>.md` | the run's lead | `run-record.json` |
| Task file | `factories/<name>/tasks/<id>.md` (task files adapter only) | the factory's lead | `task.json` |
| Checkpoint | `agents/<role>/state.md` | the agent that holds the role | `checkpoint.json` |
| Role file | `type/roles/<role>.md` in a factory type; generic roles in the core skill | the type's author | `role.json` |
| Brief | none: the opening message to an agent | the lead, or the orchestrator for a new lead | `brief.json` |
| Steward report | `steward/<date>.md` and `steward/latest.json` (same fields) | the steward | `steward-report.json` |
| Factory status | `factories/<name>/status.json` (`status-<area>.json` with several areas) | that area's lead | `status.json` |
| Waiting on the owner | `status/waiting.json` | the orchestrator | `waiting.json` |
| Agents | `status/agents.json` | the orchestrator | `agents.json` |
| Schedules | `status/schedules.json` | the orchestrator | `schedules.json` |
| Tools | `status/tools.json` | the orchestrator | `tools.json` |

Notes on single records:

- **Request.** `kind` is one of `ask-orchestrator`, `question`, `todo`, `fyi`, `approval`. A question needs `question`; a todo needs `what` and `useful_until`; an approval needs `what`, `for` (`merge`, `plan`, `change`, `effect` or `setup`), `evidence`, `undo`, `expires_at`, and either one `hash` or a list of effect `hashes` from one plan version. `topic` lets a new request with the same factory and topic join the open one. The answer never goes in this file.
- **Change.** `class` is `tighten` or `loosen`, and `class_rule` names the fixed-list item that decided it (`unlisted` means loosen). Once approved, it must carry the validator output, and a loosening must cite its approval event. `steps` is the apply checklist, each step safe to repeat, with `done_at` filled as it goes.
- **Intake item.** `kind` is `request`, `event`, `hand-off` or `proposal`. An event adds `severity`, `incident_key` and `triaged_at`. A hand-off adds `from_factory` and `from_task`, and its `trust` is the lowest trust of the sources behind it. `fields` holds what the receiving intake needs; they are descriptions and are never run.
- **Run record.** Its lists only grow: entries are added, never edited or removed. `timeline` holds every stage change and notable step with its time. `result` stays `null` while the run is open.
- **Task file.** `stage` is `ready`, `build`, `review`, `waiting` or `done`, with `stage_since`. `blocked` is a separate flag; `waits_on` says what it waits on. A superseded task is `done` with `closed_reason: superseded by v3`.
- **Checkpoint.** Under 4 KB, which a schema can't check, so the steward does. Pointers by id only, no copies of other files and no credentials. The files of record win where they disagree.
- **Brief.** It is not stored as its own file. It uses the record form so every brief carries the same fields, and `lead_number` when it starts a new lead.
- **Steward report.** In the core, `proposals` is always empty; proposals come with stage 2.
- **status.json.** `readings` (at most 24) and `agents` are optional; `taken` records each intake item taken or rejected, which is how the Queue stage is counted.
- **tools.json.** The core fills `tools` only. `relay`, `triage` and `last_alert_test` are filled once those exist in stage 2.

## Ledger events

One file per event, never edited, moved or deleted. Every event has `id`, `kind`, `by`, `factory` (`null` for project-level), `source`, `hash` and `policy_hash`. Each kind adds its own fields:

| Kind | Written by | Adds |
|---|---|---|
| `asked` | the orchestrator, when it gives out a number | `number`, `request`, and `card` when it went on a card |
| `approval` | the orchestrator | `request`, `for`, `approved_by` (`owner` in the core), `hashes` when one card covers several effects |
| `answer` | the orchestrator | `request`, `answer` |
| `withdrawn`, `expired` | the orchestrator | `request`, `reason` |
| `change` | the orchestrator | `change`; the body holds a copy of the approved files |
| `hand-off` | the orchestrator | `intake`, `to_factory` |
| `intent` | the agent doing the effect, before the call | `effect_type`, `effect_key`, `effect_id`, `approval` (the approval event, or the policy that makes it auto) |
| `done`, `done-by-owner` | the agent doing the effect; the orchestrator for `done-by-owner` | the effect fields and `evidence` |
| `verified`, `failed`, `unverifiable`, `pending-check` | the checking agent | the effect fields, `checker`, `evidence`; `pending-check` also `next_check_at` |

All steps of one effect share its `effect_id`, which is the id of its `intent` event. `source` always points to something that can be opened again: an approval cites the card's decision id, the owner's message id, or the PR number and merge commit.

## Checking a record

Every schema carries one filled example under `examples`. To check the schemas and their examples, with the `jsonschema` package (a development dependency, not one `ns.py` needs):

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
