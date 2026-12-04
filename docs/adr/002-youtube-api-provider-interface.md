# ADR-02: YouTube API Provider Interface and Mocking Strategy

## Status
Accepted

## Context
Vidora interacts with the official YouTube Data API v3 for video metadata lookup, candidate search, and channel metadata retrieval. As documented in [[youtube-api-quotas]], daily API quota limits and network variability require strict isolation between external API calls, local ranking/filtering logic, and deterministic automated tests.

## Decision
1. **Provider Abstraction:** Define `BaseYouTubeProvider` and implement `YouTubeDataAPIV3Provider` in `src/provider.py` so external YouTube Data API v3 calls and response normalization remain isolated from server routing and analysis logic.
2. **Deterministic Testability:** Allow dependency injection of a mock or fixture-backed client and keep CI tests offline using recorded fixtures rather than live API calls.
3. **Safe Error Handling:** Normalize missing resources, invalid identifiers, and API failures into structured `YouTubeProviderError` exceptions without leaking secrets, tokens, or raw internal stack details.
4. **Bounded Network Calls:** Apply a positive finite `YOUTUBE_API_TIMEOUT_SECONDS` value (30 seconds by default) to both API-key and OAuth HTTP transports, as described in [[youtube-api-timeouts]].

## Consequences
* **Positive:** Enables unit and integration testing without burning daily API quota; makes future API adapter updates localized to `src/provider.py`.
* **Negative:** Requires maintaining normalized dictionary schemas and keeping mock/fixture payloads aligned with expected API response shapes.
