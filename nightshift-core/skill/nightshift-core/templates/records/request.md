---
# Template: request. Fields: schemas/records/request.json. Rules: actions.md, "ask the orchestrator", "ask the owner", "request approval".
# Write with: ns.py record write request --from FILE. The file is never edited; answers go to the ledger.
id: null  # required; stamped by ns.py
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; stamped by ns.py from --role: the asker
run: null  # the asker's run id, if any
short: null  # required; about 28 characters, at most 40
kind: null  # required; ask-orchestrator | question | todo | fyi | approval
factory: null  # required; factory name, or null for project-level
topic: null  # same factory and topic joins the open request
question: null  # required if kind is ask-orchestrator, question or fyi
what: null  # required if kind is todo or approval
why: null  # required; why it matters
options: []  # each {option: ..., note: ...}; put the recommended one first
recommendation: null
urgency: null  # required; now | today | whenever
deadline: null  # required; ISO time, or null for none
safe_default: null  # required; a safe, reversible default, or the word none
blocks: []  # required; task ids this blocks, [] if none
for: null  # required if kind is approval; merge | plan | change | effect | setup
hash: null  # required if kind is approval (or hashes): the exact content hash
hashes: []  # required if kind is approval (or hash): each {effect: ..., hash: ...}, one plan version
evidence: []  # required if kind is approval; links or ids
effect_type: null  # the registry name, for an effect
undo: null  # required if kind is approval
expires_at: null  # required if kind is approval
useful_until: null  # required if kind is todo
plan: null  # plan slug and version, e.g. pricing-toggle/v2
---

## Details

<!-- Anything longer than one line: context, what was tried, what each option costs. Never secrets. -->
