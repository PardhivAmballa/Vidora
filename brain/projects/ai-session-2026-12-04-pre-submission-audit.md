---
title: AI Session 2026-12-04 - Pre-submission Audit and Requirement Fixes
tags: [ai-session, stage-4, audit, review]
status: complete
---

# AI Session 2026-12-04: Pre-submission Audit and Requirement Fixes

Recorded under the SDLC AI-assisted development policy. Tool: Claude Code (coding assistant), driven by a team member who reviewed every change before it was committed.

## Goal
Audit Vidora against the three course documents (Project Statement, Wizards SRS, SDLC and Workflow), fix only the genuine requirement gaps, and prove the Stage 4 checks live before submission.

## What the session did
- Read the SRS and Project Statement in full and built a requirement-by-requirement compliance matrix.
- Fixed D-08 (FR-3 recommendation query was alphabetical), D-09 (FR-1.3/FR-1.4 candidate count and category name) and D-10 (the `search.list` 100-calls-per-day bucket, up-front workflow reservation and ledger remaining budget); see [[quota-concurrency-and-budgeting]] and [[metadata-tfidf-similarity-and-constraints]].
- Completed the PARA folders, brain note frontmatter, skill note citations (SB-3), the MCP tool reference and troubleshooting guide (`docs/api.md`), the branching strategy, and CI build, lint and note-schema steps.
- Ran the offline suite (323 passed, 6 skipped), the capped live API tests (10/10) and a live MCP client run of FR-1 to FR-5 (14/14 checks, with no playlist write).

## What worked
- Checking each audit finding against the exact SRS wording before changing code kept the changes small; two findings (DM-1 token deletion, renaming tools) were rejected because the SRS does not require them.
- Writing each regression test first and confirming it failed on the old code.
- Running the CI steps locally from the parsed workflow file caught a broken command before it was pushed.

## What failed or needed correction
- A generated CI command had its `\n` escapes turned into real newlines; it was found by parsing the YAML and fixed.
- A live-check script read the wrong response key for FR-2 (`source_channel` instead of `source_channel_title`); the product was correct.
- Earlier in the project the assistant added a co-author trailer to commits, which the team did not want; commits are now made by team members only.

## Human review
All changes stay uncommitted until a team member reviews them; playlist creation was not confirmed by the assistant.

Related: [[stage-4-review]], [[stage-4-review-demo-plan]], [[adr-governance-workflow]].
