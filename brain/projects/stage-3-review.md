---
title: Stage 3 Review (Testing and CI)
tags: [project, review, stage-3, testing, ci]
status: complete
---

# Stage 3 Review: Testing and CI

## Objective

Prove FR-1 to FR-5 and the safety, security and quota requirements with automated tests that run offline in CI, record defects with regression tests, and evaluate the `video-to-playlist` skill. Full results are in `docs/testing.md`; defects are in `docs/defects.md`; traceability is in `docs/traceability.md`.

## Results

| Check | Result |
| :--- | :--- |
| Offline suite (`python -m pytest`) | 302 passed, 0 failed, 6 skipped by design |
| Live suite (`tests/test_live_api.py`, 500-unit cap) | 10 / 10 passed |
| `local-check` skill | 5 / 5 steps PASS |
| CI (`offline-pr-checks`) | Tests, SKILL.md frontmatter, wikilink check and secret scan on every push |

Test levels: unit (similarity, duration parsing, quota, provider, OAuth, analytics), integration (MCP handlers with a fake provider), system (FR-1 to FR-5 over real MCP stdio in `tests/test_e2e_mcp.py`), negative and security tests, and opt-in live tests.

## Defects

Five defects were logged, each with a regression test (TQ-8):

- D-01 public API errors reported as `AUTH_REQUIRED` (see [[oauth2-token-lifecycle]]).
- D-02 Shorts and very short clips in playlist proposals (see [[playlist-constraint-algorithm]]).
- D-03 broken brain wikilinks (see [[para-knowledge-management]]).
- D-04 server modules pushed before their dependencies.
- D-05 the OAuth CLI ignored `.env`, found while testing with the MCP Inspector.

## What went well

- The fake YouTube backend let the end-to-end tests exercise the real MCP protocol without network access or quota.
- Quota tests proved the pre-flight rule from [[quota-concurrency-and-budgeting]]: an over-budget request is rejected before any API request is sent, even under concurrent calls.
- Security tests cover the threats in [[prompt-injection-defense]]: untrusted titles cannot confirm a playlist, and errors never contain keys, tokens or request URLs.

## Problems and how they were handled

- Manual testing found D-05, which unit tests missed because each test set environment variables directly. The new regression test loads a real `.env` file from a temporary folder.
- A CLI test could read a developer's real `.env` once the fix was in place; it was made hermetic.
- The traceability matrix lacked Issue and PR columns; it was rebuilt as `docs/traceability.md`. The team used commits and one pull request rather than GitHub Issues, so future work should open an Issue first.

## Lessons

- Run the documented setup steps by hand at least once per stage; they catch configuration bugs that unit tests do not.
- Every defect gets a test that fails without the fix before the fix is merged.

## Next stage

Stage 4: live review. The plan is in [[stage-4-review-demo-plan]].

## Related notes

- [[stage-2-review]]
- [[github-actions-ci-setup]]
- [[sqlite-fixture-caching]]
- [[log|Activity Log]]
