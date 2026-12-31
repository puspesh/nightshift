---
plan: approval-rules
version: 3
factory: nightshift-dev
area: core
lead: dev-lead
---

# S7 Approval rules (AR-n)

## Goal and why

Serves G1. S7 is in wave 2B and depends on S4 (plans approved on a card). The spec ("Later: the orchestrator approves under a rule") lets the owner and the orchestrator agree a rule for a class of similar plans, so the orchestrator approves such plans without a card each time. Code plans are approved by merge, so rules matter for plans that aren't code: a content factory's plans (S12) are the first users. Today the ledger schema already allows `approved_by: AR-1`, but nothing defines a rule, checks one, records its conditions, suspends it, or lets a plan start under it.

## Scope

- A rule record, `rules/AR-<n>.md`, project-level policy: its exact text is approved by the owner through the change path, like principles.md.
- `ns.py rule check`: evaluates a rule's conditions and its fixed exclusions for one plan request, and prints each with pass or fail.
- Approvals under a rule: the orchestrator writes the approval with `approved_by: AR-<n>` and every condition's result; `tasks from-plan` accepts it for a card plan.
- Suspending: a bad outcome suspends the rule at once; the owner can revoke a rule at any time; each change is a ledger event.
- The sample: 1 in N approvals under a rule is shown to the owner afterwards.
- The steward's check that no plan started under a suspended, revoked or expired rule, and that bad outcomes suspended their rule.

## Out of scope

- Rules for effects (merges, deploys, sends). An effect's pre-check keeps counting only the owner's approvals (`effects.py`), as the core does; the spec's examples and its "rules matter for plans that aren't code" are about plans. A later plan may extend rules to effects with the owner's decision.
- Proposing rules automatically from a track record (S11, steward in full).
- Showing the sample in the daily report (S5). Until S5, the sample goes to the owner as a normal request.
- Which class of plans the first rule covers: the owner's decision (spec, open questions), asked when the first factory needs one.

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### The rule record

`rules/AR-<n>.md`, front matter (schema `schemas/records/rule.json`, template `templates/records/rule.md`):

| field | meaning |
|---|---|
| `id` | `AR-<n>`, given by `number give AR` (the orchestrator's number writer, as for R-numbers) |
| `covers` | one line: the class of plans, in words |
| `factories` | the factories it applies to (names), or `all` |
| `when` | a list of conditions, each one of the kinds below with its value |
| `reviewer` | `fresh_different_model`: a reviewer other than the plan's own reviewer passed the plan, on a model different from both the lead's and the plan reviewer's. The evidence is each reviewer's own `review` ledger event for the frozen plan's hash (D1, D2) |
| `sample` | N: every Nth approval under the rule is shown to the owner afterwards |
| `expires` | a date; no approval after it |
| `status` | `active`, `suspended` or `revoked` |

Condition kinds, each machine-checked against the frozen plan (`v<N>/`) and the request, never by a factory name:

| kind | value | passes when |
|---|---|---|
| `max_size` | S, M or L | every task's size is at most the value |
| `touches_only` | path globs | every task's touches match one of the globs |
| `no_new_effect_types` | true | every effect type the plan's Effects section names is in the factory's effective registry |
| `inside_envelope` | true | the plan's envelope table is inside the factory's envelope (the same reader as S4 D2) |
| `trusted_input` | true | the plan's input (its intake item, if any) came from a trusted source (intake `trust`) |

Fixed exclusions, checked for every rule whatever its `when` says (spec: "A rule never covers ..."): the request is `for: plan` only; the plan holds no product decision (its frozen decisions.md has no decision that is `major`, `open`, or decided by the owner, and none of its open decisions in design.md; P5: product decisions are the owner's); the plan names no change to goals, policy, guardrails, roles or limits (its design.md has no such section and its touches don't include nightshift.yaml, principles.md, rules/, factory.yaml or policy-kind context docs); its input is trusted; it is inside the envelope. A rule whose `when` omits one of these still gets it checked.

A rule is policy: it is added or changed only by a change the owner approves, and revoked at once on the owner's own word (`rule revoke`, a tightening) (the change path already lists `rules/`; `classify.py` puts any change under rules/ in the owner's class). Its exact text is on the card.

### rule check

`ns.py rule check --rule AR-n --request ID` (the orchestrator only): reads the rule and the request's frozen plan, evaluates each condition and exclusion, and prints them with `pass` or `fail` and one line of evidence each. Exit 0 when all pass, exit 1 when any fails (naming it), exit 3 when the rule is not `active`, has expired, doesn't cover the request's factory, or the request is not `for: plan`.

### Approving under a rule

A plan that holds a product decision always goes to the owner, whatever rule exists. When a plan request matches an active rule, the orchestrator runs `plan check` (S4) and `rule check`; on exit 0 of both it writes the approval: `approved_by: AR-n`, `conditions` (each condition's kind, result and evidence, from rule check), and the usual `request`, `for: plan`, `hashes`. The ledger validator refuses `approved_by: AR-n` unless the writer is the orchestrator, `for` is `plan`, the rule is active and unexpired at the event's time, and `conditions` lists every condition of the rule, its reviewer condition and every fixed exclusion, each passed. Otherwise the plan goes to the owner as today.

`tasks from-plan` (S4 D2) accepts an approval under a rule as it accepts the owner's: same hashes check, plus the rule's status at the approval's time.

### Writing the rule's events (T3)

`rule` events are written only by `change apply` (actions `added` and `changed`), `rule suspend` (`suspended`) and `rule revoke` (`revoked`). `ledger append` refuses kind `rule` (D3). Each event has the fields docs/formats.md already gives it (the `rule` row of the ledger table, merged with T2), and T3 follows them as written:

- **`change apply`.** When an approved change adds or changes a file under `rules/`, it writes one `rule` event per rule file: `rule: AR-n`, `action: added` for a new file or `changed` for an existing one, `change` (the change's id, which `rule check` reads to find the applied change and to refuse a change cited twice), hash the rule file as written, and source the change's ledger event. A change that touches no rule writes none, and applying the same change twice writes no second event. Without this step no rule is ever in force.
- **`rule revoke --rule AR-n --source card:<id>|message:<id> --reason R`** (the orchestrator only; exit 3 for any other role or another source kind). The owner's own word to revoke applies at once, as a tightening (docs/formats.md, "Approval rules"): it sets the rule's `status: revoked` and writes the event, action `revoked`, the owner's card or message as its source, `reason`, factory null. A rule already revoked exits 3. A revoked rule comes back only through a new change the owner approves. docs/cli.md gets the command next to `rule suspend`. This covers the revoke half of acceptance check 4, which no task held.

### Sample

The rule's approvals are counted in ledger order; the Nth, 2Nth and so on is marked `sampled: true` on the approval event. For each sampled approval the orchestrator raises a request to the owner ("approved under AR-n, for your review"), which needs no answer to proceed; an owner who overturns it starts the bad-outcome path below. When S5 exists, the daily report shows them instead.

### Suspending and revoking

A bad outcome suspends the rule at once (spec): a failed acceptance check on a plan approved under it, more than 2 review rounds on one of its tasks, a rollback of one of its effects, or the owner overturning one of its approvals. `ns.py rule suspend --rule AR-n --reason R --source S` (the orchestrator) sets `status: suspended` and writes a ledger event (kind `rule`, action `suspended`, the evidence as source). The orchestrator runs it on the event it sees; the steward finds any it missed. Lifting a suspension or changing a rule is a change the owner approves (action `changed`). Revoking is a tightening: the owner's own word to revoke (a card or message) applies at once; the orchestrator sets `status: revoked` and writes the event (action `revoked`) citing it, with no change waiting for approval. Expiry needs no event: rule check refuses after `expires`.

### Steward

A new steward check `rules`: an approval under a rule that was suspended, revoked or expired at the approval's time; a bad outcome (as above) on a plan approved under a rule that is still active; a sampled approval with no request raised.

### Order with other running work

T3 also waits for core-follow-ups-4 T5, which reads decisions.md strictly. The first rule must not be switched on before that fix, and T3 is the task that makes switching one on possible.


Shared files: ns.py (S2 T4, S3 T3), schemas/records/ledger-event.json (S2 T1), adapters/task_store/files/from_plan.py (S4 T2), steward.py and roles/steward.md (S1, merged), roles/orchestrator.md and replies.md (S2 T4, S3 T4), docs/cli.md and docs/formats.md (most plans). Each task here on one of those files starts after the other plans' running tasks on that file are merged, and branches from the base after them; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. The new commands write only project files (rules/, the ledger, requests): no outside effect. No rule is created by this plan; the first rule is the owner's decision.

## Acceptance checks

Frozen for version 3 (P7). Version 2 changed only what decision D2 changed. Version 3 adds the `change apply` step and `rule revoke` to T3 and records D3. Tasks not changed carry over.

1. `schemas/records/rule.json` and its template have a filled example that validates; the ledger kind `rule` (actions `added`, `changed`, `suspended`, `revoked`) and the approval fields `conditions` and `sampled` are defined; a change under rules/ is classed as the owner's. Tested.
2. `rule check` passes a plan that meets every condition and fails, naming it, each condition kind in turn (one test per kind), the reviewer condition (no fresh reviewer, or one on the lead's or the plan reviewer's model), and each fixed exclusion even when the rule's `when` omits it, including a plan whose decisions.md holds a major, open or owner's decision; the reviewer condition reads only `review` events: a `review` written by a role that isn't a reviewer of that factory is refused by the ledger, a review for another factory, plan or hash doesn't count, and a pass followed by a fail from the same role is a fail; exit 3 for a suspended, revoked or expired rule, another factory, or a request not for a plan. Tested.
3. The ledger refuses `approved_by: AR-n` from any role but the orchestrator, for anything but a plan, under a rule not active at the time, with a failed condition, or with `conditions` missing any of the rule's conditions or fixed exclusions; it accepts a valid one. `tasks from-plan` creates tasks from a card plan approved under an active rule and refuses one approved under a rule suspended before the approval. Tested.
4. The Nth approval under a rule is `sampled: true` and a request is raised for it; others are not. `rule suspend` writes the event and later rule checks exit 3; an owner's revoke applies at once. Tested.
5. The steward's `rules` check reports each of its three findings. Tested.
6. roles/orchestrator.md, replies.md and roles/steward.md say when the orchestrator approves under a rule, what it records, when it suspends, and that a rule's text is the owner's to approve, each written once (others cite it). docs/cli.md and docs/formats.md describe the new command and records (type principle D2).
7. Generic: conditions are kinds with values; no vendor, tool or factory name in code, schemas or rules; `secrets scan` and the genericity check pass.
8. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test adds a rule through an approved change, approves a card plan under it, samples one, suspends the rule on a failed check and sees the next plan go to the owner.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The project runs on 0.1.0 until a new version is approved, and no rule exists until the owner approves one.

- A rule approves more than the owner meant. Mitigation: the fixed exclusions, conditions checked by code against the frozen plan, the sample, suspension on any bad outcome, and expiry.
- A rule edited after approval. Mitigation: rules/ is config under the change path; the steward's config check finds an edit with no approved change.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 (revised after the drift check) is minor and settled.
