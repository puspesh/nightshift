---
# Template: doc edit. Fields: schemas/records/doc-edit.json; storage and the doc-edit ledger kind: docs/formats.md, "Learning".
# Write with: ns.py lessons draft. Writer: the steward, at lessons/<yyyy-mm>/<id>.md. Nothing changes without the owner's typed accept; no reply means no change.
id: null  # required; given by ns.py id new; also the file name
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; steward
run: null
number: null  # required; L-<n>, given once with number give L
factory: null  # required; the factory whose doc it edits, or null for a project-wide doc
doc: null  # required; a path under nightshift/, or repo:<path>
doc_kind: null  # required; reference | repo | principles | policy
place: null  # required; one rule id such as [R-12], or a heading; for add, the place it goes after
action: null  # required; add | reword | merge | retire
old: null  # required; the exact text replaced, null for add
new: null  # required; the exact new text, null for retire
why: null  # required; one line
origins: []  # required; the lesson ids it was drafted from
state: null  # required; open | accepted | rejected | dropped | applied | withdrawn (mirrors the doc-edit ledger events; withdrawn when its factory ends)
first_shown: null  # required; when a posted daily report first showed it, null until then
redraft: false  # optional mirror; lessons apply sets true when the doc no longer holds the old text once, and lessons draft then drafts its lessons again
---
