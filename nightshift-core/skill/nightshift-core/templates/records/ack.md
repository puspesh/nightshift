---
# Template: announcement ack. Fields: schemas/records/ack.json; storage: docs/formats.md, "Announcements".
# Write with: ns.py announce ack ID. Writer: the agent that read it, at announcements/<id>/acks/<role>-<lead number>.md. A second ack changes nothing.
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; stamped by ns.py from --role: the agent that read it
run: null
lead_number: null  # required; from status/agents.json, 1 for an agent without one
thread: null  # the agent's thread from status/agents.json; none for the orchestrator
read_at: null  # required
---
