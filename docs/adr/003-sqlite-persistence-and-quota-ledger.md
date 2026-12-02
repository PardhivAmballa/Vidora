# ADR-03: SQLite Persistence and Quota Pre-flight Ledger

## Status
Accepted

## Context
Vidora operates under daily quota limits and benefits from optional local caching and quota accounting. As analyzed in [[sqlite-fixture-caching]], [[youtube-api-quotas]] and [[quota-concurrency-and-budgeting]], the system needs pre-flight budget enforcement, thread-safe tracking, and optional SQLite storage without making SQLite mandatory for basic operation.

## Decision
1. **Optional SQLite Backend:** Implement `QuotaAndCacheService` in `src/quota.py` with optional SQLite backing for `quota_ledger` and `metadata_cache`, allowing in-memory/stateless operation when no database path is provided.
2. **Pre-flight & Concurrency Control:** Validate estimated cost plus safety reserve before API calls and guard state updates and SQLite transactions with a lock.
3. **Credential Hygiene:** Store only non-secret operational metrics, cache keys, normalized payloads, and timestamps; never persist OAuth tokens or secrets in SQLite.

## Consequences
* **Positive:** Prevents accidental quota overruns; speeds up repeated lookups when caching is enabled; keeps core functionality decoupled from disk persistence.
* **Negative:** Requires managing SQLite connection lifecycle and schema/TTL configuration across environments.
