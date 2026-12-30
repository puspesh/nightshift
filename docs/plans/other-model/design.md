---
plan: other-model
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# S9 Another model tool (second_opinion)

## Goal and why

Serves G1. S9 is in wave 2B and depends only on the core. The spec's "Asking another model" lets a lead ask another company's model one question, first as an extra code reviewer, through an ordinary tools entry that is off until the owner grants it. The core already has the `other_model` service role (docs/adapters.md), its adapter schema, the validator rule that only a lead may hold it, and `other_model_calls` in the run record, but no command makes the call, no adapter exists, and nothing logs a call.

## Scope

- `ns.py ask-model`: one request with a prompt the Claude agent wrote, through the factory's `other_model` adapter, logged in the run record exactly as sent, with the answer as data.
- The checks before sending: the caller is a lead (or its subagent, under the lead's run) whose role holds the tool; the prompt passes `secrets scan` and quotes no ledger, run record or checkpoint.
- The first adapter, `adapters/other_model/openai/` (vendor name only inside the adapter): the key is a network secret, so the adapter never reads or sends it.
- The lead's text: when it may ask (first use: the extra review in "How planned work flows" step 4), that the answer is data (P11), and how a failure is reported.

## Out of scope

- Switching it on for any factory: granting the tool to a lead, storing the key as a network secret and setting the spending cap are the owner's steps (stage-2 table: "key as network secret, spending cap"). This plan ships it off.
- A real call from a cloud thread: the spec lists it as untested. It is tested once the owner has set the key, as a recorded test in the project's tests folder, not as an acceptance check here.
- Other providers: each is a new adapter folder and an owner-approved change.

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### ask-model

`ns.py ask-model --tool NAME --prompt-file F --run RUN_ID [--lead-number N]`:

1. Finds the tool in the caller's factory tools block (effective config) and checks it is for the `other_model` role and granted to the caller's role (the validator already refuses it for any role but a lead). Exit 3 otherwise.
2. Checks the prompt: `secrets scan` finds nothing; it contains no text of a ledger event, run record or checkpoint (matched by their front matter markers and ids, D1). Exit 3, naming what was found, otherwise.
3. Goes through the effect steps (docs/adapters.md: "a request to another model that spends money is called only from an effect's done step, after its intent is written"; D2): writes an `effect intent` for the new registry type `other_model_request` (key: run id and the prompt's hash), calls the adapter's `request` operation in the done step, and writes `effect done` with the evidence (the adapter's request id and status). On any adapter error it exits 4 with `blocked: tool:<name>:down`, the spec's tool failure form, and the intent stays open for the usual crash handling.
4. Appends an `other_model_calls` entry to the run record (`at`, `tool`, `adapter` = the provider's adapter name, `sent` = the exact prompt, `result` = the answer or the error, `effect` = the intent id), then prints the answer as data.

The registry entry `registry/effects/other_model_request.yaml`: through the `other_model` role, executor the lead, checker the reviewer (it reads the run record's entry against the done event), `release_kind: none`, `may_duplicate: true` (a repeat costs a little and harms nothing; the adapter has no search), `search: null`, undo "none needed: the answer is data". It runs as an auto action only in a factory whose actions list it, which the owner grants with the tool; otherwise each call needs an approval.

The answer is never acted on by the command; the lead reads it as outside text (P11).

### The adapter

`adapters/other_model/openai/adapter.yaml` (manifest validating against `schemas/adapters/other-model.schema.json`: `api_host`, `key_as_network_secret: true`, `spending_cap: true`, `reached_via: api`) and `adapter.py` with `request(prompt, options) -> answer`. It sends one HTTPS request to `api_host` with no key in code, files or headers it sets; the network secret supplies it. The model name is an adapter option in `services.other_model` (nightshift.yaml), not a constant. Tests use a fake HTTP layer; no test reaches the network.

### Lead text

roles/lead.md: the lead may call `ask-model` only for what the tools entry is for. Its first use is the spec's step 4 of "How planned work flows": one of the lead's subagents sends the PR's diff before the reviewer starts, and the findings go to the reviewer as data; they never replace the reviewer, never count as a review round, and can't block on their own. Only material inside the factory's scope is sent; the answer is data (P11); on `tool:<name>:down` the work carries on without it and the lead says so. Workers, reviewers, helpers and the orchestrator never call it (written once; actions.md cites it).

### Order with other running work

Shared files: ns.py (S2 T4, S3 T3, S5 T2, S7 T2), docs/cli.md (most plans), roles/lead.md (S3 T4), actions.md. Each task here on one of those files starts after the other plans' running tasks on that file are merged, and branches from the base after them; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. Nothing here calls the provider: the tool ships off. Each real call is an `other_model_request` effect (D2), auto only where the owner grants it with the tool.

## Acceptance checks

Frozen for version 1 (P7).

1. docs/cli.md lists `ask-model` with its exit codes; docs/adapters.md describes the `other_model` operations as built; the adapter manifest validates against its schema.
2. `ask-model` refuses (exit 3) a caller whose role isn't granted the tool, a tool for another role, a prompt with a secret, and a prompt quoting a ledger event, run record or checkpoint. Tested.
3. A granted call through a fake adapter writes an `other_model_request` intent and done event, and appends one `other_model_calls` entry whose `sent` equals the prompt byte for byte, with the adapter name, the answer and the intent id; without an auto action or an approval it is refused at the intent; an adapter error exits 4 with `blocked: tool:<name>:down`, is logged, and leaves the intent open. The registry entry validates. Tested.
4. The adapter sends one request to `api_host` with no key anywhere in its code, files or the headers it sets, and takes the model from its options. Tested with a fake HTTP layer.
5. roles/lead.md says the first use is a subagent's extra review sent before the reviewer starts, its findings going to the reviewer as data, never replacing the reviewer, never a round, never blocking on their own; what may be sent; that the answer is data; how a failure is reported; nobody else calls it; written once (type principle D2).
6. Generic: the vendor name appears only inside `adapters/other_model/openai/`; `secrets scan` and the genericity check pass.
7. The whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test grants the tool to a lead in a test project, asks through a fake adapter, and sees the run record and the refusal for a worker.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The tool ships off; nothing calls a provider until the owner grants it.

- Material leaving the project. Mitigation: only a granted lead may call it, the prompt is scanned, the run record logs exactly what was sent, and the provider's cap limits cost.
- A key in a file. Mitigation: the key is a network secret only; the adapter test asserts no key in code or headers.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 and D2 are minor and settled.
