# Vidora Defect Log

Stage 3 deliverable. Each defect lists how it was found, the fix and the regression test that guards it (TQ-8). Test results are in [testing.md](testing.md).

**Severity:** High = a functional requirement fails or the build breaks; Medium = a feature works only with a workaround; Low = documentation or tooling only.

## Summary

| ID | Title | Severity | Found | Status | Fix commit | Regression test |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| D-01 | Public `videos.list` errors reported as false `AUTH_REQUIRED` | High | 2026-11-27 | Fixed | `f0834ca` | `test_api_client_and_user_client_isolation`, `test_http_error_mapping_distinguishes_non_auth_errors` |
| D-02 | Shorts and very short clips included in playlist proposals | Medium | 2026-11-27 | Fixed | `c09263a` | `test_playlist_proposal_excludes_shorts_and_ultra_short_clips`, `test_playlist_early_stop_respects_shorts_and_two_minute_boundary` |
| D-03 | Unresolved `[[wikilinks]]` in the Second Brain | Low | 2026-11-27 | Fixed | `c09263a`, `c879a0a` | CI step "Validate brain wikilinks" |
| D-04 | `main` could not import the server: modules it imports were not committed | High | 2026-11-28 | Fixed | `86276c1`, `6438922`, `f0834ca`, `1f249cb` | CI test run imports `src.server`; `tests/test_quota.py`, `tests/test_similarity.py`, `tests/test_provider.py` |
| D-05 | `python -m src.oauth_auth --authorize` ignored `.env` | Medium | 2026-11-29 | Fixed | D-05 fix (2026-12-02) | `test_cli_authorize_loads_oauth_paths_from_env_file`, `test_cli_env_file_does_not_override_shell_values` |
| D-06 | YouTube API requests had no configurable transport timeout | Medium | 2026-12-04 | Fixed | — | `test_configured_timeout_is_used_for_api_key_and_oauth_transports`, `test_invalid_configured_request_timeout_is_rejected` |
| D-07 | Conflicting audio and metadata languages passed the playlist filter | Medium | 2026-12-04 | Fixed | — | `test_language_constraint_rejects_audio_language_conflicting_with_metadata` |
| N-01 | MCP Inspector shows an error for `prompts/list` | — | 2026-11-29 | Not a defect | — | — |

## Details

### D-01: Public `videos.list` errors reported as false `AUTH_REQUIRED`
- **Requirement affected:** FR-1.6, FR-3.6 (clear and correct error messages).
- **Found by:** live verification of FR-1 to FR-5 with the demo runner.
- **Symptom:** a public video lookup that failed with `HttpError` was reported as `AUTH_REQUIRED`, telling the user to log in again even though no login was needed.
- **Cause:** the public API-key client and the OAuth user client were not separated, and non-authentication HTTP errors were mapped to `AUTH_REQUIRED`.
- **Fix:** separate clients for public (API key) and user (OAuth) calls in `src/provider.py`; HTTP errors now map to `FORBIDDEN`, `INSUFFICIENT_PERMISSIONS`, `CHANNEL_REQUIRED`, `NOT_FOUND` or `INVALID_REQUEST`. Refreshed OAuth tokens are also saved back to the token file.
- **Regression tests:** `tests/test_provider_extended.py::test_api_client_and_user_client_isolation`, `::test_http_error_mapping_distinguishes_non_auth_errors`; `tests/test_oauth_auth.py::test_load_saved_credentials_reads_env_and_persists_refreshed_token`.

### D-02: Shorts and very short clips included in playlist proposals
- **Requirement affected:** FR-5.2, FR-5.4 (educational playlist within constraints).
- **Found by:** reviewing live playlist proposals.
- **Symptom:** proposals for lecture topics included YouTube Shorts and clips of a few seconds.
- **Fix:** `create_constrained_playlist` excludes Shorts and videos under 120 seconds, and reports each exclusion.
- **Regression tests:** `tests/test_server.py::test_playlist_proposal_excludes_shorts_and_ultra_short_clips`, `::test_playlist_early_stop_respects_shorts_and_two_minute_boundary`.

### D-03: Unresolved `[[wikilinks]]` in the Second Brain
- **Requirement affected:** SB-1 (notes linked with wikilinks), SK-2.2 (`brain-refine`).
- **Found by:** the CI brain wikilink check and Obsidian's unresolved-link view.
- **Symptom:** links such as `[[inbox/]]` and `[[resources/…]]` in `brain/index.md`, `stage-2-design-tracking`, `adr-governance-workflow` and `para-knowledge-management` pointed at no note.
- **Fix:** links rewritten to note names, and folder references changed to plain text (`c09263a`); index rebuilt and five FR wikilinks replaced with plain IDs (`c879a0a`).
  - **Regression check:** the CI wikilink validation fails when a referenced note is missing.

### D-04: `main` could not import the server because modules it imports were not committed
- **Requirement affected:** build integrity; TQ-5 (CI must pass).
- **Found by:** integration audit before committing the quota module.
- **Symptom:** at `c09263a`, `src/server.py` imported `src.provider`, `src.quota`, `src.similarity` and `src.analytics`, but none of these files were in the repository yet, so the server could not start and the CI test job failed on `main`.
- **Cause:** server code was pushed before the modules it depends on, which were owned by different team members.
- **Fix:** each owner committed their module with its tests on 2026-11-28: `src/quota.py` (`86276c1`), `src/similarity.py` (`6438922`), `src/provider.py` (`f0834ca`) and `src/analytics.py` (`1f249cb`).
- **Regression tests:** the CI test run imports `src.server` on every push, so a missing module fails the build; module tests in `tests/test_quota.py`, `tests/test_similarity.py`, `tests/test_provider.py` and `tests/test_analytics.py`.
- **Process change:** commit dependencies before or together with the code that imports them.

### D-05: `python -m src.oauth_auth --authorize` ignored `.env`
- **Requirement affected:** NFR-SEC-3 (users must be able to log in again), README setup instructions.
- **Found by:** manual testing with the MCP Inspector: tools returned `AUTH_REQUIRED`, and running the documented authorize command failed.
- **Symptom:** `Set GOOGLE_OAUTH_CLIENT_SECRETS_FILE to your local Google OAuth Desktop-app client file.` even though `.env` set it. When only that variable was set by hand, the token was saved to the default folder, where the MCP server (configured by `.env`) did not look.
- **Cause:** the MCP server and the demo runner load `.env`, but the OAuth CLI did not.
- **Fix:** `main()` in `src/oauth_auth.py` calls `load_env_file()` before starting the flow; values already set in the shell take precedence (Stage 4 clean-up).
- **Regression tests:** `tests/test_oauth_auth.py::test_cli_authorize_loads_oauth_paths_from_env_file` (fails without the fix), `::test_cli_env_file_does_not_override_shell_values`. The existing CLI test was made hermetic so it never reads a developer's real `.env`.

### D-06: YouTube API requests had no configurable transport timeout
- **Requirement affected:** NFR-PERF-1 (bounded, configurable API request timeouts).
- **Found by:** reviewing the provider transport against the authoritative SRS.
- **Symptom:** API-key and OAuth calls used the HTTP library's default timeout, so slow or stalled requests were not bounded by Vidora configuration.
- **Fix:** configure both transports through `YOUTUBE_API_TIMEOUT_SECONDS`, defaulting to 30 seconds, and reject non-positive, non-finite, or malformed values.
- **Regression tests:** `tests/test_provider_extended.py::test_configured_timeout_is_used_for_api_key_and_oauth_transports`, `::test_invalid_configured_request_timeout_is_rejected`.

### D-07: Conflicting audio and metadata languages passed the playlist filter
- **Requirement affected:** FR-5.3 (only include candidates whose requested language is confirmed).
- **Found by:** reviewing the live English playlist preview and checking the selected video's official language metadata.
- **Symptom:** a candidate with `defaultLanguage=en-GB` and `defaultAudioLanguage=hi` passed an English constraint because the filter accepted any matching language field.
- **Fix:** when audio-language metadata is present, require it to match the requested language; use the video's default metadata language only when audio language is absent.
- **Regression test:** `tests/test_server.py::test_language_constraint_rejects_audio_language_conflicting_with_metadata`.

### N-01: MCP Inspector error for `prompts/list` (not a defect)
- **Observation:** the Inspector's message log shows `ERROR` for `prompts/list` on connect.
- **Analysis:** Vidora exposes tools and resources only and declares no prompts capability; the Inspector probes `prompts/list` regardless. Tools and resources list and run normally.
- **Decision:** closed as expected behaviour; no change.
