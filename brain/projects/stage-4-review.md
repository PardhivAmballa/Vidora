---
title: Stage 4 Review (2026-12-04)
tags: [project, review, stage-4, live-demo]
status: in-progress
---

# Stage 4 Review: Live Demonstration

## Outcome

The final local checks and read-only live tool demonstrations were completed on 2026-12-04. Stage 4 remains in progress: the live playlist proposal was not confirmed, and no YouTube playlist was created. Creating a playlist requires the user to approve the exact proposal.

The sanitized live report is `logs/2026-12-04-stage4-live.json`. It is ignored by Git.

## Local verification

| Check | Result |
| :--- | :--- |
| `python -m compileall src tests` | PASS |
| `pytest -v` | 309 passed, 0 failed, 6 live-only tests skipped |
| `python -m pytest tests/test_e2e_mcp.py -q` | 9 passed; MCP stdio integration uses the fake YouTube backend |
| `python -c "import src.server"` | PASS |
| `git diff --check` | No whitespace errors; pre-existing Obsidian workspace files produced line-ending conversion warnings |

## Live tool results

Calls used the official YouTube Data API v3 through Vidora's registered tool handlers. OAuth was refreshed in memory only; the saved token file was not modified.

| Requirement / tool | Result |
| :--- | :--- |
| FR-1 `get_similar_videos` for `jNQXAC9IVRw` | Completed, 3 ranked videos |
| FR-1 `get_similar_videos` for `aqz-KE-bpKQ` | Completed, 3 ranked videos |
| FR-2 `get_similar_channels` for `@GoogleDevelopers` | Completed, 3 ranked channels |
| FR-4 `analyse_library` | Completed for 136 items; all three collections were available; no previous snapshot existed for period comparison |
| FR-3 `get_recommendations` | Completed; 0 ranked results were returned from the available collections |
| FR-5 playlist proposal | Awaiting confirmation; no write was attempted |

The final preview selected 7 videos totaling 89.78 minutes against a 90-minute budget, with a 60-minute per-video maximum and 6 constraint notes. The metadata-grounded analysis is that the selected titles cover distributed systems and operating systems; it does not claim that the videos were watched or independently assessed.

## Defect found and fixed

The first live English preview accepted a candidate whose API metadata reported `defaultLanguage=en-GB` and `defaultAudioLanguage=hi`. Because the old filter accepted any matching field, this contradicted the requested English audio constraint. The implementation now prioritizes audio language and falls back to default metadata language only when audio metadata is absent. The conflict was rejected by the follow-up live preview and is guarded by a regression test; see [[playlist-constraint-algorithm]] and D-07 in `docs/defects.md`.

## `brain-query` walkthrough

Question: Why does Vidora reject work before calling YouTube when quota is low?

Answer: `QuotaAndCacheService.reserve_usage` checks the estimated operation cost plus the safety reserve under a lock, and records the reservation before the provider call. If the usable budget is insufficient, it raises `QuotaExceededError` before any request is sent. The lock prevents concurrent operations from reserving the same remaining units. The path from requirement to implementation is [[quota-concurrency-and-budgeting]] and [[youtube-api-quotas]] → [ADR-03](../../docs/adr/003-sqlite-persistence-and-quota-ledger.md) → [`QuotaAndCacheService.reserve_usage`](../../src/quota.py) → [`test_e2e_quota_rejected_before_any_api_call`](../../tests/test_e2e_mcp.py) and [`test_concurrent_reservations_cannot_spend_the_same_remaining_quota`](../../tests/test_quota.py).

## Product skill and release

The `video-to-playlist` flow reached the seed metadata overview, similarity results, proposal, and short analysis. The flow intentionally stopped at the confirmation gate; no exact proposal approval was supplied. The live client walkthrough, user approval, and actual account write remain pending.

The existing `v1.0.0` tag remains unchanged. No commit, push, or new tag was created.

## Related notes

- [[stage-4-review-demo-plan]]
- [[playlist-constraint-algorithm]]
- [[quota-concurrency-and-budgeting]]
- [[log|Activity Log]]
