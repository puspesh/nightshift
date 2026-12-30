---
# Template: role file. Fields: schemas/records/role.json. Writer: the type's author.
# A type's role extends a generic one (roles/lead.md, worker.md, reviewer.md) and adds only its own lines.
skill: null  # required
written_at: null  # required
role: null  # the author's role, if an agent wrote it
run: null
name: null  # required; the role this file describes, e.g. dev-lead
kind: null  # required; lead | worker | reviewer (the orchestrator's helpers are core roles)
extends: null  # the generic role it extends
purpose: null  # required
inputs: []  # required
tools: []  # required; service roles or tool keys, never vendor names
checks: []  # required
may_decide: []  # required
asks_when: []  # required
reports: []  # required
---

## Instructions

<!-- Only what this role adds to the generic role it extends. Cite rules by id. -->
