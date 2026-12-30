---
# Template: approval rule. Fields: schemas/records/rule.json; the fixed exclusions and the ledger kind: docs/formats.md, "Approval rules".
# Policy: added or changed only through a change the owner approves (its exact text is on the card); the owner's own word to revoke applies at once.
id: null  # required; AR-<n>, given once by the orchestrator; also the file name rules/AR-<n>.md
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; the orchestrator, which writes it when the approved change is applied
run: null
short: null
covers: null  # required; one line: the class of plans it covers
factories: null  # required; a list of factory names, or all
when: []  # required; conditions, each {kind, value}: max_size S|M|L, touches_only [globs], no_new_effect_types true, inside_envelope true, trusted_input true
reviewer: null  # required; fresh_different_model
sample: null  # required; N: every Nth approval under the rule is shown to the owner afterwards
expires: null  # required; yyyy-mm-dd, no approval after it
status: null  # required; active | suspended | revoked
---
