---
plan: content-type
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S12 Content factory type

## Goal and why

Serves G1. S12 makes the second factory type, so the core runs a factory that has no repo and no code host: its plans live in project files and are approved on a card (S4), its places are connectors and a calendar, and the owner publishes by hand. The stage 1 sketch (`types/_sketches/content.yaml`) already showed the core needs nothing code-specific for this. S12 turns it into a real type a project can install with `/factory new content`. It depends on plan `calendar`, which adds the generic calendar role the owner asked for ("keep functionality of multiple providers ... start with basic").

## Scope

- `types/content/`: `type.yaml`, `registry.yaml` (publish_post, send_email), `principles.md` (C1 to C5) and three roles (content-lead, writer, post-checker).
- The sketch's content part retires; its test runs against the real type.
- An end-to-end test of a content factory's week and the CHANGELOG entry.

## Out of scope

- Publishing by an agent. In v1 the owner publishes and sends by hand, and the lead records it (`effect done-by-owner`). An automatic publisher is a later plan with its own adapter.
- Any calendar provider other than the `files` one (plan calendar, D1).
- The website factory type (S16).

## Design

All paths are in `nightshift-core/`. A bare D-number names a decision in decisions.md; the type's principles are written "type principle Cn" for this type and "type principle Dn" for the development type.

### type.yaml

From the sketch, with these settled:
- `services: required: [task_store, calendar]`. The calendar is a service role now, so `tools.calendar` is `role: calendar`, not a connector (D1).
- `tools`: `drive` (connector `docs_store`, for drafts and the approved packages), `design` (connector `design_tool`, optional, with its sign-in setup step), `calendar` (role `calendar`), `web` (connector `web_fetch`, for the post-checker's signed-out read) and `tasks` (role `task_store`).
- `plan_home: {where: project_files, path: "factories/{factory}/plans/{slug}/", approved_by: card}`. Plans go through S4's card path: `plan freeze`, `plan check`, the owner's card.
- `scope: {drive: ["Content/**"], design: ["Content/**"], calendar: ["Content calendar"]}`, one area `posts` led by `content-lead`.
- `actions: {publish_post: approval, send_email: approval}`, `mode: hands-on`, `lifetime: always-on`.
- One goal G1 ("Posts go out on schedule", measured from verified `publish_post` effects in the ledger), the envelope, guardrails and intake (`post-request`) as in the sketch.
- A weekly schedule trigger: "Plan the week from the calendar."

### registry.yaml

`publish_post` and `send_email`, as in the sketch: executor `owner`, keyed by item id and package hash, verified by the post-checker. `send_email` is `never_auto` and has no undo. Nothing an agent does outside the project is in the registry, so nothing can run without the owner.

### principles.md (for the owner to approve with this plan)

| Id | Rule |
|---|---|
| C1 | **Only the approved package goes out.** The text, image, list and time the owner publishes are the package whose hash the plan's approval names. |
| C2 | **The owner publishes and sends.** No agent posts, sends or schedules anything public in v1; the lead records the owner's action. |
| C3 | **Every claim has a source.** A fact, number or quote in a draft cites where it came from, and the post-checker checks it. |
| C4 | **Voice and audience come from the context docs.** A draft names the context doc version it follows. |
| C5 | **Every planned item is on the calendar.** The lead adds an entry for each item in an approved plan, and keeps its status current. |

### Roles

`roles/content-lead.md` (plans the week from the calendar and the intake, writes card plans, keeps the calendar, records the owner's publish), `roles/writer.md` (drafts in `drive` inside the scope, never publishes) and `roles/post-checker.md` (checks each package against its plan and sources, and verifies a published post signed out through `web`). Each extends the core's generic role text and cites it rather than repeating it (type principle D2).

### Sketch

`types/_sketches/content.yaml` is removed. tests/sketches runs the content checks against `types/content/` plus a made-up factory file, and the website sketch stays as it is.

### Order with other running work

T1 waits for calendar T2 (the `calendar` role and the files adapter its check 1 uses). T4 comes after it. No shared core file.

## Effects

Each task's code PR is `merge_code_pr`, a task of this plan once the owner approves it. The type adds two owner-executed effect types; installing the type in a project is a `/factory new` change the owner approves.

## Acceptance checks

Frozen for version 1 (P7).

1. `types/content/` matches schemas/config/factory-type.schema.json and the config validator (as tests/types/development does), its registry matches registry/effect.schema.json and only tightens, and `/factory new content` proposes a change for a test project with the calendar's files adapter and a made-up drive connector. Tested.
2. Each role file is a valid role record and cites the core's generic role; principles.md lists C1 to C5. Tested.
3. The sketch's content part is gone and its checks pass against the real type. Tested.
4. An end-to-end test runs a content factory's week in a test project: an intake item, a card plan frozen, checked and approved, calendar entries added by the lead, a writer's draft, the owner's publish recorded with `effect done-by-owner`, and the post-checker's check. A writer adding a calendar entry and any agent calling publish are refused.
5. Generic: no vendor, tool or factory name outside adapter folders and connector names; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. No project uses the type until the owner approves a `/factory new content` change.

- A post goes out that wasn't approved. Mitigation: the owner publishes by hand (C2), and the package hash ties the published post to the approval (C1).

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open for the build. C1 to C5 are policy, so the owner approves their text with this plan. D1 is minor and settled.
