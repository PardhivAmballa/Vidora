---
title: YouTube API Request Timeouts
tags: [youtube, api, reliability, NFR-PERF-1]
status: reference
---

# YouTube API Request Timeouts

Vidora applies a finite timeout to every HTTP request made through its official YouTube Data API v3 provider. This bounds the wait for stalled network operations on both public API-key calls and OAuth-authorized collection calls.

## Configuration and implementation

- Set `YOUTUBE_API_TIMEOUT_SECONDS` in the local environment or `.env`.
- The default is 30 seconds when the setting is absent.
- Values must be positive, finite numbers; malformed values fail during provider setup rather than silently disabling the timeout.
- `src/provider.py` creates the `httplib2` transport for API-key requests and wraps the timeout-configured transport with `AuthorizedHttp` for Google OAuth credentials.
- Provider tests replace the API client builder, so timeout behavior is verified without network access or real credentials.

This setting bounds individual API requests, not the overall duration of a multi-request workflow. Retry delays and pagination can make the complete operation take longer.

See [[youtube-api-quotas]], [[oauth2-token-lifecycle]], and ADR-02 in `docs/adr/002-youtube-api-provider-interface.md`.
