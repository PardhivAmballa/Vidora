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
| D-08 | Recommendation search query built from alphabetical, not frequent, keywords | High | 2026-12-04 | Fixed | — | `test_interest_keywords_are_ranked_by_frequency_without_noise`, `test_recommendation_search_query_uses_most_frequent_interests` |
| D-09 | Similar-video ranking omitted category name and candidate tags; candidate count fixed | Medium | 2026-12-04 | Fixed | — | `test_metadata_text_includes_category_name_from_id_or_name`, `test_similar_videos_ranks_candidates_with_batched_tags_and_category`, `test_similar_videos_candidate_pool_is_configurable_and_bounded` |
| D-10 | `search.list` daily call limit not tracked; proposal lookups reserved after the first call; ledger lacked remaining budget | Medium | 2026-12-04 | Fixed | — | `test_search_list_daily_limit_rejects_before_any_api_call`, `test_playlist_proposal_reserves_planned_calls_before_first_api_call`, `test_sqlite_ledger_records_remaining_budget_and_search_calls_across_restart` |
| D-11 | Recommendations empty when the user's interests are mixed | High | 2026-12-04 | Fixed | — | `test_recommendations_search_narrows_when_a_query_finds_nothing` |
| D-12 | Search quota kept when recommendations had no keywords to search | Low | 2026-12-04 | Fixed | — | `test_recommendations_without_interests_refund_both_search_reservations` |
| D-13 | Rejected OAuth access token was never refreshed by the provider's retry | Low | 2026-12-04 | Fixed | — | `test_rejected_access_token_is_refreshed_and_request_retried` |
| D-14 | Demo runner `--confirm-playlist` created a playlist without showing it for approval | High | 2026-12-04 | Fixed | — | `test_confirmed_creation_requires_approval_of_the_shown_proposal` |
| D-15 | `get_similar_videos` dropped the error code for an invalid video ID | Low | 2026-12-04 | Fixed | — | `test_invalid_video_id_error_names_its_code` |
| D-16 | Demo launcher missing from the repository; secret scan read ignored files | Low | 2026-12-04 | Fixed | — | CI step "Secret scan on tracked files" |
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

### D-08: Recommendation search query built from alphabetical, not frequent, keywords
- **Requirement affected:** FR-3.2, FR-3.3 (find the user's interests and rank by similarity to them).
- **Found by:** pre-submission audit; an in-memory run sent the query `2020 2023 824 about academy and consensus course distributed explain`.
- **Cause:** `_interest_keywords` in `src/analytics.py` returned `sorted(set(words))`, and `get_recommendations` searched with the first ten, so numbers and stop words were chosen instead of the main interests.
- **Fix:** keywords are counted and ordered by frequency (ties alphabetical); English stop words, pure numbers and URL text are dropped.
- **Regression tests:** `tests/test_analytics.py::test_interest_keywords_are_ranked_by_frequency_without_noise`, `tests/test_server.py::test_recommendation_search_query_uses_most_frequent_interests`.

### D-09: Similar-video ranking omitted category name and candidate tags; candidate count fixed
- **Requirement affected:** FR-1.3 (configurable maximum candidate count), FR-1.4 (title, description, tags and category name in one TF-IDF text).
- **Found by:** pre-submission audit against the SRS wording.
- **Cause:** `build_metadata_text` ignored the category, and search results (which carry no tags or category) were ranked before any metadata lookup. The candidate count was fixed at `max(2 * top_k, 10)`.
- **Fix:** the category name (from a static table of YouTube category IDs, so no extra API call) is added to the text; candidates get tags and category from one batched `videos.list` call (1 unit) before ranking; `get_similar_videos` accepts an optional `max_candidates` (1–50, same default). FR-4 top categories also report `category_name`.
- **Regression tests:** `tests/test_similarity.py::test_metadata_text_includes_category_name_from_id_or_name`, `::test_shared_category_name_raises_similarity_when_other_text_is_equal`; `tests/test_server.py::test_similar_videos_ranks_candidates_with_batched_tags_and_category`, `::test_similar_videos_candidate_pool_is_configurable_and_bounded`.

### D-10: Quota tracking gaps against SRS §2.5, FR-5.5 and §6.1
- **Requirement affected:** SRS §2.5 (track the separate 100-calls-per-day `search.list` bucket), FR-5.5 / NFR-PERF-2 (reserve quota for planned calls before the first API call), §6.1 (the quota record stores the remaining budget).
- **Found by:** pre-submission audit.
- **Cause:** only quota units were tracked; a playlist proposal reserved its candidate lookups one at a time after the search had already run; ledger rows had no remaining-budget column.
- **Fix:** `QuotaAndCacheService` tracks `search.list` calls per quota day and rejects a request before any call when either limit would be exceeded; the proposal reserves the search plus 50 lookups up front and refunds the lookups it did not send; ledger rows store `search_calls` and `remaining_budget`, and older ledgers are upgraded in place.
- **Regression tests:** `tests/test_quota.py::test_search_list_daily_call_bucket_is_tracked_separately_from_units`, `::test_sqlite_ledger_records_remaining_budget_and_search_calls_across_restart`, `::test_sqlite_ledger_from_older_schema_is_upgraded_in_place`; `tests/test_server.py::test_search_list_daily_limit_rejects_before_any_api_call`, `::test_playlist_proposal_reserves_planned_calls_before_first_api_call`, `::test_playlist_proposal_refunds_unused_lookups_after_review`.

### D-11: Recommendations empty when the user's interests are mixed
- **Requirement affected:** FR-3.3.
- **Found by:** live run on a library spanning unrelated interests: status `completed`, 0 recommendations.
- **Cause:** the search query joined the top 10 keywords; `search.list` returned no candidates for it, while 5 or 3 keywords returned 20.
- **Fix:** search the top 5 keywords, then once more with the top 2 if nothing new is found (the second search is reserved just before it is sent); the summary says when nothing was found.
- **Regression test:** `tests/test_server.py::test_recommendations_search_narrows_when_a_query_finds_nothing`.

### D-12: Search quota kept when there was nothing to search
- **Requirement affected:** BR-4 (accurate quota ledger).
- **Fix:** when no interest keywords exist, the 100 reserved units are released along with the `search.list` call.
- **Regression test:** `tests/test_server.py::test_recommendations_without_interests_refund_both_search_reservations`.

### D-13: Rejected OAuth access token was never refreshed by the provider's retry
- **Requirement affected:** NFR-SEC-3.
- **Cause:** the retry assigned the read-only `expired` property of Google credentials and called a missing `authorize` method; the errors were swallowed.
- **Fix:** `refresh_credentials` accepts `force=True` and the retry uses it.
- **Regression test:** `tests/test_provider_extended.py::test_rejected_access_token_is_refreshed_and_request_retried`.

### D-14: Demo runner created a playlist without approval of the shown proposal
- **Requirement affected:** BR-1, FR-5 (explicit confirmation of the exact proposal; `AGENTS.md`).
- **Cause:** `--confirm-playlist` confirmed the new proposal immediately.
- **Fix:** the runner prints the proposal and confirms only if the user types `yes`; otherwise the check is recorded as `declined`.
- **Regression test:** `tests/test_demo_runner.py::test_confirmed_creation_requires_approval_of_the_shown_proposal`.

### D-15: Invalid video ID error lost its code
- **Requirement affected:** FR-1.6.
- **Fix:** `get_similar_videos` reports `Provider error (INVALID_VIDEO_ID): …`.
- **Regression test:** `tests/test_server.py::test_invalid_video_id_error_names_its_code`.

### D-16: Demo launcher missing; secret scan read ignored files
- **Found by:** project audit.
- **Fix:** `run_vidora_demo.cmd` recreated and no longer ignored; the CI secret scan reads only files listed by `git ls-files`, so it also runs correctly on a developer machine with local credentials.

### N-01: MCP Inspector error for `prompts/list` (not a defect)
- **Observation:** the Inspector's message log shows `ERROR` for `prompts/list` on connect.
- **Analysis:** Vidora exposes tools and resources only and declares no prompts capability; the Inspector probes `prompts/list` regardless. Tools and resources list and run normally.
- **Decision:** closed as expected behaviour; no change.
