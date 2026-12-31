---
# Template: ledger event. Fields: schemas/records/ledger-event.json; what each kind adds: docs/formats.md, "Ledger events".
# Write with: ns.py ledger append KIND (effect steps: ns.py effect ...; asked: ns.py number give). Never edited, moved or deleted.
id: null  # required; stamped by ns.py
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
kind: null  # required; approval | asked | answer | change | hand-off | withdrawn | expired | intent | done | done-by-owner | not-done | verified | failed | unverifiable | pending-check | announcement | numbered | rule
role: null  # required; stamped by ns.py from --role: the writer
run: null
factory: null  # required; factory name, or null for project-level
source: null  # required; {kind: ..., id: ...}, {kind: pr, pr: ..., commit: ...} or {kind: url, url: ...}
hash: null  # required; what this kind hashes (formats.md)
policy_hash: null  # required; filled by ns.py from the policy in force
short: null
request: null  # required if kind is asked, approval, answer, withdrawn or expired
number: null  # required if kind is asked (R-<n>, or L-<n> from the steward) or doc-edit (L-<n>)
card: null  # decision card id, for asked events posted as a card
for: null  # required if kind is approval; merge | plan | change | effect | setup
hashes: []  # an approval under a rule must have them; each {effect: ..., hash: ...}, when one card covers several effects
approved_by: null  # required if kind is approval; owner, or AR-<n> for an approval under a rule (then for is plan)
answer: null  # required if kind is answer
option: null  # approval and answer: the tapped option's label, word for word, when the source is a card (ledger append needs it then); none for other sources
change: null  # required if kind is change, or a rule event added or changed
intake: null  # required if kind is hand-off
to_factory: null  # required if kind is hand-off
effect_type: null  # required if kind is an effect step
effect_key: null  # required if kind is an effect step
effect_id: null  # required if kind is an effect step; the intent's id
approval: null  # required if kind is intent (or auto_policy): the approval event id
auto_policy: null  # required if kind is intent (or approval): the policy hash listing the action as auto
evidence: null  # required if kind is done, done-by-owner, not-done or a check; {object_id, url, status_code, content_hash, note}, at least one
checker: null  # required if kind is verified, failed, unverifiable or pending-check
next_check_at: null  # required if kind is pending-check
reason: null  # required if kind is withdrawn or expired, or a rule event suspended or revoked
action: null  # required if kind is announcement (sent | resent | ended), rule (added | changed | suspended | revoked) or doc-edit (accepted | rejected | reworded)
doc: null  # if kind is doc-edit: the doc the edit changes, as the edit names it
place: null  # if kind is doc-edit: the place in that doc the edit changes
old_hash: null  # required if kind is doc-edit: the hash of the old text (of the empty text for add)
new_hash: null  # required if kind is doc-edit: the hash of the exact text to be written (of the empty text for retire)
edit: null  # required if kind is doc-applied: the doc edit applied by lessons apply (the doc owner); the body holds the whole new doc
announcement: null  # required if kind is announcement; the announcement's id
rule: null  # required if kind is rule; AR-<n>
conditions: []  # an approval under a rule must have them; each {name, result: pass, evidence}, as rule check printed it
sampled: null  # true on every Nth approval under a rule, shown to the owner afterwards
plan: null  # required if kind is review: the frozen plan reviewed, <slug>/v<N>
result: null  # required if kind is review: pass | fail
---

<!-- Body only for a change event: a full copy of the approved files. -->
