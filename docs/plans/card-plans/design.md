---
plan: card-plans
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S4 Non-code plans approved on a card

## Goal and why

Serves G1. S4 is in wave 2A and depends only on the core. The content factory (S12) and other factories that have no code repo keep their plans in project files and get them approved on a card. lead.md already says how (`approved_by: card`, a frozen `v<N>/` copy, hashes on the request), but nothing makes the copy, checks it again when the answer comes, or validates such a plan home. Without this a non-code factory can't run a plan.

## Scope

- `ns.py plan freeze` and `ns.py plan check`: make the frozen `v<N>/` copy and its hashes, and check them again.
- The orchestrator's step on an answer to a plan card: hash the frozen files again; if anything changed, the approval is void and it asks again.
- The validator: a `card` plan home lives in project files.
- `tasks from-plan` reads a frozen `v<N>/work-plan.md` the same way as a merged one.

## Out of scope

- `plan graph` (writing a plan's Graph section from its task table): also listed as a stage-2 command, but not part of S4's row. The lead asks the orchestrator where it belongs.
- Approval rules (S7) and the content type (S12), which use this.
- How the card looks: the orchestrator's existing card rules (replies.md) apply; this plan only adds what the card carries.

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### Where the files are

A card plan's home is `factories/<name>/plans/<slug>/` (the spec's folder layout). The lead drafts in that folder. `v<N>/` under it holds each frozen version and is never edited.

### plan freeze

`ns.py plan freeze --factory F --slug S` (the plan's lead only, with `--lead-number`):

- reads `version` from the draft's design.md and work-plan.md (they must agree), refuses if `v<N>/` exists already (exit 3: a frozen version is never rewritten), and copies design.md, work-plan.md and decisions.md into `v<N>/`;
- checks the task table with the same parser as `tasks from-plan`, so a broken table fails before the card is sent;
- prints the hashes of `v<N>/design.md` and `v<N>/work-plan.md` (from `nslib.hashing`), which the lead puts on its request (`for: plan`, `hashes`), as lead.md already says.

decisions.md is copied for the record but not hashed: decisions logged while the card waits don't void it (spec, "Approving plans").

### plan check

`ns.py plan check --factory F --slug S --version N --request ID` hashes the frozen files again and compares them with the request's `hashes`. Exit 0 when they match; exit 1 with the file that changed when they don't. The orchestrator runs it before it writes the approval event for a plan card (roles/orchestrator.md, replies.md): on a mismatch the approval is void, it writes nothing, and it asks again with fresh hashes.

### Validator

`rule_plan_home` gains the card case: `approved_by: card` needs `where: project_files`, and `path` must sit under `factories/{factory}/plans/`. (The merge case is already checked.) docs/config.md's `plan_home` example is changed to match.

### tasks from-plan

It takes the frozen path (`--plan factories/F/plans/S/vN/work-plan.md`) like any other; the task ids are `<slug>/v<N>/T<n>` as docs/plan-tasks.md says. For a card plan that needs approval (D2: the factory's effective `mode` is `hands-on`, the plan's envelope table goes beyond the factory's envelope, or a `for: plan` request exists for its hashes), from-plan refuses it, exit 3, unless an approval event's hashes match `v<N>/`. A plan that may start without approval (automatic mode, inside the envelope, no request) needs no approval event: the frozen copy and the lead's logged start decision are its record (lead.md "When it may start without approval"). This plan adds tests for a frozen card plan in each case.

### Order with other running work

Shared files: docs/config.md (fixes T1), ns.py (S1 T2, S2 T4, S3 T3), validate.py (S3 T2), roles/orchestrator.md and replies.md (fixes T1, S1 T2, S2 T4, S3 T4), roles/lead.md (S1 T4, S3 T4), docs/cli.md and docs/formats.md (most plans). This plan's tasks on those files start only after the others' tasks on the same file are merged, and branch from the base branch after them.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. The new commands write only project files inside the factory's own plan folder: no outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. `plan freeze` makes `v<N>/` with the three files, prints both hashes, refuses an existing `v<N>/` (exit 3), a version mismatch between the two files and a broken task table (exit 1), and any role but the factory's lead. Tested.
2. `plan check` passes for unchanged frozen files and fails, naming the file, when design.md or work-plan.md in `v<N>/` changed; a change to decisions.md doesn't fail it. Tested.
3. roles/orchestrator.md and replies.md say the orchestrator runs `plan check` before writing a plan card's approval, and asks again on a mismatch, written once.
4. The validator refuses `approved_by: card` outside project files or outside `factories/{factory}/plans/`. Tested.
5. `tasks from-plan` creates `<slug>/v<N>/T<n>` tasks from a frozen card plan; when the plan needs approval (D2) it refuses one with no approval event for its hashes, and when it may start without approval (automatic mode, inside the envelope, no request) it needs none. Tested: hands-on without approval (refused), hands-on with a matching approval, automatic inside the envelope (created), automatic beyond the envelope without approval (refused).
6. docs/cli.md and docs/formats.md describe `plan freeze`, `plan check` and the frozen folder, in the PR that makes old text stale (type principle D2); `plan` no longer exits 9 for these two (it still does for `plan graph`).
7. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass.
8. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test freezes a plan, approves it by a card answer, changes a frozen file and sees the approval refused.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The project runs on 0.1.0 until a new version is approved, and the one factory there plans by merge, so nothing running changes.

- A plan edited after its card was sent. Mitigation: the frozen copy, the hashes on the request and `plan check` before the approval is written.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 is superseded by D2 (minor, settled, after the drift check).
