# Decisions: control-page

## D1: counts and orders are computed once into status/page.json; time-dependent states are decided by the page

- size: minor
- status: settled
- options: compute everything in the page's script from the raw status files; compute everything in ns.py into page.json; compute counts and orders in ns.py and decide time-dependent states in the page
- choice: page.json, written by `status rebuild`, holds counts, orders and inputs; the page decides block states, health problems and the status line at view time
- why: the spec asks that every count come from one source, the same as its list, which Python computes under the core's tests; but status is only as fresh as each file, so a state that depends on the clock must be decided when the page is viewed, or a lead that went silent after the last rebuild would still show running (reviewer's drift check).
- decided_by: dev-lead
- decided_at: 2026-12-30T15:05:00Z
- supersedes: none
- source: none

## D2: the page passes file paths exactly as the files listing gives them

- size: minor
- status: settled
- options: build paths by hand; use the paths the listing returns
- choice: use the listing's paths
- why: a hand-typed folder path with a trailing slash was refused in the 29 Dec page test; the listing's own paths were accepted.
- decided_by: dev-lead
- decided_at: 2026-12-30T15:05:00Z
- supersedes: none
- source: none
