# Decisions: core-follow-ups-4

## D1: the orchestrator records the tapped option, and the steward checks it fits

- size: minor
- status: settled
- options: leave card sources unconfirmable; say in steward.md where a tap can be read; record the tapped option in the approval or answer event and check it against the card
- choice: record the option and check it against the card
- why: no platform tool returns the tapped option, so there is nowhere to point the steward. Only the orchestrator sees the tap, in its wake. Writing the label into the event puts the fact next to the approval it explains (type principle D2: one place for each fact), and the steward can still check that the card exists, is the owner's card for that request, and lists an approving option of that name. The tap itself stays the orchestrator's word, so such events are listed in every report under `confirmed_on_record`, apart from `confirmed`, and steward.md states the limit; and a platform tool that returns taps can be added as a second check later.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:44:00Z
- supersedes: none
- source: none

## D2: a flagged approval is followed through its flag's request

- size: minor
- status: settled
- options: let `--from` take a list of event ids to drop; add a `settled` list the steward fills by hand; name the events on the flag and follow them through its request
- choice: name the events on the flag and follow them through its request
- why: the request already holds the outcome (the owner's answer), and the orchestrator already records it. Only that answer settles the events: an expiry or a withdrawal is not the owner's decision, so the events go back to `to_confirm` (a withdrawal that joins another request follows that one). Following the events through the request needs no new owner step and no hand-kept list, and the steward can't drop an event without the owner's answer. It works the same for any factory and any approval source.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:44:00Z
- supersedes: none
- source: none

## D3: an odd size cell asks the owner, with or without largest_plan

- size: minor
- status: settled
- options: count an odd cell as beyond only when largest_plan is set; count it as beyond always
- choice: always
- why: the function's own rule is that a plan that doesn't show it fits asks the owner. A cell that isn't S, M or L doesn't show a size at all, so it can't be shown to fit any envelope.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:44:00Z
- supersedes: none
- source: none

## D4: a decisions file has one title, and "None" only as a whole line

- size: minor
- status: settled
- options: keep accepting free text that starts with "None" and any `#` headings; accept only one `#` title and an exact "None", "None open" or "None yet" line, with or without a full stop
- choice: one title and the exact lines
- why: the reviewer showed that text after "None" or under a second title can carry a decision that `no_product_decision` then doesn't see. The exact forms cover every plan written so far, and anything else fails closed, so the owner is asked instead.
- decided_by: dev-lead
- decided_at: 2026-12-31T02:46:00Z
- supersedes: none
- source: none
