# Decisions: relay

## D1: one pure relay core with a thin shim per runtime

- size: minor
- status: settled
- options: write the relay for one platform; one pure core function with a small shim per platform
- choice: one pure core with a shim per platform
- why: the owner's calendar rule (31 Dec) asks for a generic role with swappable providers. A pure function of request, store, clock and config can be tested in the suite with no outside service, and a new platform is a new shim folder with no change to the logic. JavaScript is the one language both candidate platforms (Cloudflare Workers and a Vercel function, R-14) run without a build step, so the core has no dependencies and node runs its tests.
- decided_by: dev-lead
- decided_at: 2026-12-31T03:25:00Z
- supersedes: none
- source: none
