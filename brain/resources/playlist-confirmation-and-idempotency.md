---
title: Playlist Confirmation Gate and Idempotency
tags: [playlist, confirmation, security, FR-5, NFR-SEC-6]
status: reference
---

# Playlist Confirmation Gate and Idempotency

## Overview
Notes on safeguarding write operations that modify a user's YouTube account, specifically playlist creation and item insertion.

## Key Points
- Require explicit user confirmation tied to the exact proposed playlist contents and constraints before performing mutations.
- Reject modified proposals or stale/replayed confirmations on the server side.
- Two stages: the propose call writes nothing and returns a `proposal_id`; the confirm call sends `proposal_id` with `confirmed=true`. Resubmitting the proposal object is optional, and if sent it must match the stored digest exactly.
- The playlist is created from the server's stored copy of the reviewed proposal, whose SHA-256 digest is re-verified at confirmation. Any `topic`, `total_duration_minutes`, `max_video_length_minutes`, or `language` sent with the confirmation must match that copy.
- Proposals expire after 15 minutes, can be confirmed once, and only from the same MCP connection. Language input is normalized to a BCP-47 code (for example `English` becomes `en`) before any quota or API use.
- Handle partial insertion failures and uncertain outcomes safely without misreporting full completion.

## Related Notes
- [[playlist-constraint-algorithm]]
- [[oauth2-token-lifecycle]]
- [[stage-2-design-tracking]]
