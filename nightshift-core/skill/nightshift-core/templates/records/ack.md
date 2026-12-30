---
# Template: announcement ack. Fields: schemas/records/ack.json; storage: docs/formats.md, "Announcements".
# Write with: ns.py announce ack ID. Writer: the thread that read it, at announcements/<id>/acks/<thread>.md. A second ack changes nothing.
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; stamped by ns.py from --role: the agent that read it
run: null
thread: null  # required; the thread id from status/agents.json, also the file name; the role name for the role with no thread id (the orchestrator)
read_at: null  # required
---
