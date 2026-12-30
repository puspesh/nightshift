# Decisions: control-page

## D1: the page's counts and orders are computed once, into status/page.json

- size: minor
- status: settled
- options: compute everything in the page's script from the raw status files; compute it in ns.py during status rebuild into page.json and let the page render it
- choice: page.json, written by `status rebuild`
- why: the spec asks that every count come from one source, the same as its list; computing it in Python puts that logic under the same tests as the rest of the core, and the steward and the daily report can read the same file. The page still reads live files and computes ages itself.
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
