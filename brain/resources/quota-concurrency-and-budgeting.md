# Quota Concurrency and Pre-flight Budgeting

## Overview
Notes on enforcing daily API quota budgets safely across concurrent workflows in Vidora without overspending or double-counting reserved units.

## Key Points
- Enforce pre-flight budget checks before issuing external API calls, accounting for a configurable safety reserve.
- Protect shared quota counters and SQLite ledger writes with synchronization locks so parallel requests do not spend the same remaining budget.
- Re-check remaining budget before additional pagination or follow-up steps while avoiding double-counting already reserved costs.

## Related Notes
- [[youtube-api-quotas]]
- [[sqlite-fixture-caching]]
- [[stage-2-design-tracking]]
