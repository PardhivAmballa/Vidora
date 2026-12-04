---
title: SQLite Cache Freshness and Privacy
tags: [sqlite, caching, privacy, NFR-PERF-3, DM-1]
status: reference
---

# SQLite Cache Freshness and Privacy

## Overview
Notes on optional SQLite caching for metadata lookup efficiency while keeping core server workflows independent of cache availability.

## Key Points
- Treat SQLite as an optional performance and persistence aid rather than a mandatory dependency for core discovery or playlist logic.
- Record retrieval timestamps and TTL values so stale cache entries are expired or flagged rather than presented as fresh data.
- Never persist OAuth tokens, client secrets, or personal credentials in cache tables or logs.

## Related Notes
- [[sqlite-fixture-caching]]
- [[oauth2-token-lifecycle]]
- [[stage-2-design-tracking]]
