---
# Template: lesson. Fields: schemas/records/lesson.json; storage: docs/formats.md, "Learning".
# Write with: ns.py lesson add. Writer: a lead, the orchestrator or the steward, at lessons/inbox/<id>.md; never edited. Workers put theirs in a report to their lead.
# Nothing in a lesson is a rule: only the owner's accept of a doc edit changes a doc.
id: null  # required; given by ns.py id new; also the file name
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; stamped by ns.py: a lead, the orchestrator or the steward
run: null
factory: null  # required; the factory it was learned in, or null for a project-wide lesson
origin: {}  # required; {kind, ref}: correction (message id), rejected-approval (ledger event id), review-finding (run id), incident (incident key), decision (decision id)
trust: null  # required; trusted | untrusted: the lowest trust of anything that led to it
text: null  # required; what was learned, one short paragraph
doc: null  # optional hint: the doc it belongs in
---
