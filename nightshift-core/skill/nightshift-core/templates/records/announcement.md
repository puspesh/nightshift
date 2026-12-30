---
# Template: announcement. Fields: schemas/records/announcement.json; storage and the ledger kind: docs/formats.md, "Announcements".
# Write with: ns.py announce send ... (docs/cli.md). Writer: the orchestrator. Written once, never edited; end it early with ns.py announce end.
id: null  # required; stamped by ns.py; also the folder name announcements/<id>/
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; stamped by ns.py from --role: the orchestrator
run: null
audience: null  # required; all | factory:<name> | role:<role>
text: null  # required; one short paragraph
why: null  # required; one short paragraph
urgency: null  # required; urgent | normal
sent_at: null  # required
expires_at: null  # required; in the future, at most 30 days after sent_at
request: null  # required; the request id that asked for it, or null when the orchestrator sends it on its own
holds: []  # effect types that may not start while it is in force (a freeze)
holds_in_incident: []  # held types that stay held even under an incident; each also in holds
renews: null  # the id of the announcement this one continues
---
