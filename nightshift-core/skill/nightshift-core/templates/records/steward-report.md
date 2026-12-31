---
# Template: steward report. Fields: schemas/records/steward-report.json. Rules: roles/steward.md.
# Written by: ns.py steward run (also steward/latest.json with the same fields). Writer: the steward.
id: null  # required; stamped by ns.py
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
run_at: null  # required
since: null  # where the checks started: the last run's run_at or --since; null on the first run
checks: []  # required; each {check, result, detail}
flags: []  # required; each {check, what, factory, request}
to_confirm: []  # approval events whose source the steward still has to read: each {event, source, path}, plus option when the event records one
confirmed: []  # approval event ids the steward read and confirmed; only approval events
confirmed_on_record: []  # optional; card-sourced event ids carrying option, passed on that recorded option (the tap is the orchestrator's word)
followed: []  # optional; events a flag named, each {event, request}: followed through that request until the owner answers it
settled: []  # optional; followed events whose request the owner answered, each {event, request, answer}: listed once, then dropped
proposals: []  # required; work proposals filed this run: what, factory, intake, source, trust
counts_per_action: {}  # required; verified runs in a row, keyed <factory>:<action>
auto_proposals: []  # optional; auto proposals written this run: factory, action, runs, since, request
standing: []  # optional; standing flags the owner can't act on (no request): each {check, what, factory, evidence, new}; new on the run it first appears or changes
summary_done: null  # optional; the open summary request once nothing is over steward_requests_per_run: the orchestrator withdraws it
---

## Flags

<!-- One line per flag, with the request id it was raised as. -->
