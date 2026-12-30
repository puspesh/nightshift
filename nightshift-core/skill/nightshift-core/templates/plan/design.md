---
# Template: a plan's design.md: what is built and how. Rules: roles/lead.md, "Writing a plan".
# Lives in the plan home the factory type declares (plan_home). No status here: frozen plan files are never edited.
plan: null  # required; the slug, lower-case words and hyphens
version: null  # required; 1, 2, ... A new version for any change to scope, checks or envelope (P7)
factory: null  # required
area: null  # the area, when the factory has more than one
lead: null  # required; the lead's role
---

## Goal and why

<!-- Which factory goal it serves, by id (G1), and why now. -->

## Scope

<!-- What this plan changes. -->

## Out of scope

## Design

<!-- The approach: what is touched, data, interface, diagrams. Cite context docs by path. -->

## Effects

<!-- Each outside effect: its type from the registry, and whether the factory lists it auto or approval. "None" if there are none. -->

## Acceptance checks

<!-- Frozen for this version (P7). Each check and how it is checked. The task checks in work-plan.md come from these. -->

## Risks and rollback

<!-- Include "safe to roll back: yes" or "safe to roll back: no", and the undo. -->

## Principles that apply

<!-- Ids, plus any exception with its reason. -->

## Open decisions

<!-- Ids in decisions.md. A task that waits on an open decision doesn't start. -->
