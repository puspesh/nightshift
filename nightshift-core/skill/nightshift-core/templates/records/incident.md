---
# Template: incident. Fields: schemas/records/incident.json. Rules: docs/formats.md, "Incidents".
# Write with: ns.py incident open | add | close (never record write). Writer: the factory's lead, with its lead number.
id: null  # required; the incident key (the relay's key id); a ':' is '+' in the file name
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
factory: null  # required
intake: null  # required; the event intake item taken for this key
severity: null  # required; urgent | normal | low, from the intake item
test: false  # true for the relay's weekly test alert
state: null  # required; open | closed
opened_at: null  # required
events: []  # required; each {at, kind: still-down | logs, repeat, source}; references only, never free text
closed_at: null  # required if state is closed
outcome: null  # required if state is closed; recovered | rolled-back | fixed-by-pr
outcome_source: null  # pr:<n>@<commit> for fixed-by-pr, ledger:<id> for rolled-back
---
