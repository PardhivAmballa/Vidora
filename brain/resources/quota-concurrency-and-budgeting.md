---
title: Quota Concurrency and Pre-flight Budgeting
tags: [quota, concurrency, BR-4, NFR-PERF-2]
status: reference
---

# Quota Concurrency and Pre-flight Budgeting

## Overview
Notes on enforcing daily API quota budgets safely across concurrent workflows in Vidora without overspending or double-counting reserved units.

## Key Points
- Enforce pre-flight budget checks before issuing external API calls, accounting for a configurable safety reserve.
- Protect shared quota counters and SQLite ledger writes with synchronization locks so parallel requests do not spend the same remaining budget.
- Re-check remaining budget before additional pagination or follow-up steps while avoiding double-counting already reserved costs.
- Track two limits, not one: the daily unit budget and YouTube's separate `search.list` bucket of 100 calls per day. One `reserve_usage(operation, cost, search_calls=n)` call checks both under the same lock, so a request is rejected before any API call if either would be exceeded (BR-4, TQ-6).
- Reserve the whole planned workflow up front (for a playlist proposal: one search plus up to 50 candidate lookups) and refund what was not sent, so the ledger matches the calls actually made (FR-5.5, NFR-PERF-2).
- Each SQLite ledger row records the operation, cost, time, search calls and remaining budget (SRS §6.1), so usage survives a restart.

## Where it is implemented
- Decision: ADR-003 (`docs/adr/003-sqlite-persistence-and-quota-ledger.md`).
- Code: `QuotaAndCacheService.reserve_usage` and `release_usage` in `src/quota.py`; callers in `src/server_discovery.py`, `src/server_library.py` and `src/server_playlist.py`.
- Tests: `tests/test_quota.py::test_concurrent_reservations_cannot_spend_the_same_remaining_quota`, `::test_search_list_daily_call_bucket_is_tracked_separately_from_units`; `tests/test_server.py::test_quota_reservation_blocks_before_external_calls`, `::test_search_list_daily_limit_rejects_before_any_api_call`, `::test_playlist_proposal_reserves_planned_calls_before_first_api_call` (D-10).

## Related Notes
- [[youtube-api-quotas]]
- [[sqlite-fixture-caching]]
- [[stage-2-design-tracking]]
