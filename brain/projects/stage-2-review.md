---
title: Stage 2 Review (Design)
tags: [project, review, stage-2, design]
status: complete
---

# Stage 2 Review: Design

## Objective

Turn the Stage 1 requirements into an architecture the team could build and test, record the key decisions as ADRs, and set up the Second Brain workflow skills. The plan for this stage is in [[stage-2-design-tracking]].

## Delivered

- **Design document:** `docs/architecture.md` with a component diagram, an API sequence diagram, the SQLite ER diagram, the playlist state diagram, and UML use-case and class diagrams.
- **ADRs in `docs/adr/`, each citing brain notes:**
  - ADR-01 MCP transport and server framework, from [[mcp-protocol-architecture]].
  - ADR-02 YouTube API provider interface, from [[youtube-api-quotas]].
  - ADR-03 SQLite persistence and quota ledger, from [[sqlite-fixture-caching]], [[youtube-api-quotas]] and [[quota-concurrency-and-budgeting]].
  - ADR-04 local TF-IDF similarity and confirmation gate, from [[cosine-similarity-tfidf]] and [[playlist-constraint-algorithm]].
- **Skills:** `skills/brain/brain-refine/SKILL.md`, `skills/brain/brain-query/SKILL.md` and a first working `skills/local-check/SKILL.md`.
- **Vault:** refined PARA notes, rebuilt [[index]], and every change recorded in [[log]].

## What went well

- The provider interface (ADR-02) kept the YouTube API behind one class, so every later test could swap in a fake provider and run offline.
- Writing the confirmation gate as a state diagram before coding made the safety rules (single use, exact proposal, expiry) explicit and testable.
- Brain notes written in Stage 1 were reused directly as the context section of each ADR.

## Problems and how they were handled

- **Server pushed before its dependencies:** `src/server.py` imported four modules that were not yet committed, so `main` could not start the server. Each owner committed their module the next day. Logged as D-04 in `docs/defects.md`.
- **Broken wikilinks:** folder-style links that pointed at `resources/` or `inbox/` instead of a note name did not resolve. Fixed with `brain-refine` and guarded by the CI wikilink check (D-03).
- **Skill folder layout:** the brief expects `skills/brain/…`; the brain skills were moved there during the Stage 3 clean-up.

## Lessons

- Commit shared modules before the code that imports them, or in the same pull request.
- Keep diagrams next to the code they describe and update them in the same change.
- Use plain IDs (FR-1) rather than wikilinks for requirement IDs that have no note.

## Next stage

Stage 3: build the automated test suite, record defects with regression tests, and evaluate the product skill. See [[stage-3-review]].

## Related notes

- [[stage-2-design-tracking]]
- [[adr-governance-workflow]]
- [[para-knowledge-management]]
- [[log|Activity Log]]
