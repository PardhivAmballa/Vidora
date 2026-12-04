# Vidora Testing Plan and Results

Stage 3 deliverable: the testing plan, test cases, execution results and skill evaluation results. Defects and their regression tests are listed in [defects.md](defects.md); requirement-to-test links are in [traceability.md](traceability.md).

## 1. Scope and objectives

The test suite checks that Vidora meets the SRS:

- **Functional:** FR-1 to FR-5 (similar videos, similar channels, recommendations, library analysis, constrained playlists).
- **Safety and security:** NFR-SAFE-1..3, NFR-SEC-1..6 (confirmation gate, minimum OAuth scopes, no secrets in output, prompt-injection resistance, single-use proposals).
- **Quota:** BR-4, NFR-PERF-2, TQ-6 (reject before any API call when the budget is insufficient).
- **Skills:** SK-1 (`video-to-playlist`) and SK-2.1–2.5 (Second Brain and common skills).

Out of scope: load testing and response-time targets (TBD-4 in the SRS).

## 2. Test strategy

| Level | What it covers | How it runs |
| :--- | :--- | :--- |
| Unit | Pure logic: TF-IDF ranking, ISO-8601 duration parsing, quota accounting, provider normalisation and error mapping, OAuth token handling, analytics | `pytest`, no network |
| Integration | MCP tool handlers wired to the quota service and a fake `BaseYouTubeProvider` | `pytest`, fake provider |
| System (end-to-end) | FR-1 to FR-5 through the real MCP stdio protocol: a subprocess server is started and called by an MCP client | `tests/test_e2e_mcp.py` with a fake YouTube backend |
| Negative | Invalid IDs, not-found videos and channels, quota exceeded, expired or revoked tokens, missing channel, rate limits, malformed language, replayed or tampered proposals | Spread across the files below |
| Security | No secrets or request URLs in errors, token redaction, untrusted metadata cannot trigger writes, minimum scopes | `test_security.py`, `test_provider_extended.py`, `test_oauth_auth.py`, `test_server.py` |
| Live (TQ-5) | Read-only calls to the real YouTube Data API v3 with a fixed 500-unit cap; playlist writes and OAuth are blocked | `tests/test_live_api.py`, opt-in with `VIDORA_LIVE_TESTS=1` |

**Offline by default (TQ-5):** every CI test uses mocks, fixtures or the fake provider. CI runs with an empty `YOUTUBE_API_KEY`. Live tests are skipped unless explicitly enabled, and the scheduled CI job runs them only when the repository secret is configured.

**Regression rule (TQ-8):** every fixed defect in [defects.md](defects.md) has at least one test that fails without the fix.

## 3. Environment

| Item | Local run | CI |
| :--- | :--- | :--- |
| OS | Windows 11 | Ubuntu (GitHub Actions `ubuntu-latest`) |
| Python | 3.13.1 (final local verification) | 3.11 |
| Test runner | pytest (config in `pytest.ini`: `pythonpath = .`, `testpaths = tests`) | Same |
| External services | None for the offline suite; YouTube Data API v3 for the live run only | None on push and pull request |

## 4. Test inventory

| File | Tests | Level | Main requirements |
| :--- | ---: | :--- | :--- |
| `test_similarity.py` | 8 | Unit | FR-1.4, FR-2.3, NFR-QUAL-5 |
| `test_duration_parsing.py` | 62 | Unit | FR-5.2, TQ-1 |
| `test_quota.py` | 22 | Unit | BR-4, NFR-PERF-2, NFR-PERF-3, §2.5, §6.1 |
| `test_provider.py` | 5 | Unit | FR-1.1, FR-1.2, FR-1.6, FR-2.1 |
| `test_provider_extended.py` | 31 | Unit / integration | FR-2, FR-3, FR-5.7, FR-5.8, NFR-PERF-1, NFR-SEC-2, TQ-4 |
| `test_analytics.py` | 10 | Unit | FR-3.2, FR-3.3, FR-3.4, FR-4.1–4.5 |
| `test_oauth_auth.py` | 21 | Unit / integration | NFR-SEC-1, NFR-SEC-3, FR-3.6, FR-5.7 |
| `test_demo_runner.py` | 7 | Unit | Demo tooling, NFR-SEC-2 |
| `test_placeholder.py` | 5 | Integration | Tool registration, FR-5.6 |
| `test_server.py` | 136 | Integration | FR-1 to FR-5, NFR-SAFE, NFR-SEC, BR-4 |
| `test_security.py` | 3 | Security | NFR-SAFE-1, NFR-SEC-4, BR-4 |
| `test_e2e_mcp.py` | 9 | System (MCP stdio) | FR-1 to FR-5, TQ-3, TQ-6 |
| `test_live_api.py` | 10 (6 live + 4 guard) | Live / guard | TQ-5 |
| **Total** | **329** | | |

## 5. Test cases

The table lists the key test cases per requirement. Each ID points at a real test function; the full list is in the files above.

### 5.1 Functional (FR-1 to FR-5)

| TC | Requirement | Test function | Input / condition | Expected result |
| :--- | :--- | :--- | :--- | :--- |
| TC-01 | FR-1.1 | `test_provider.py::test_extract_video_id_formats` | Bare ID, `watch?v=`, `youtu.be` and `/shorts/` URLs | All resolve to the 11-character ID |
| TC-02 | FR-1.1, NFR-SEC-4 | `test_security.py::test_malformed_video_id_rejected` | Malformed video ID | Rejected before any API call |
| TC-03 | FR-1.2–1.5 | `test_server.py::test_get_similar_videos_tool` | Valid video ID, fake candidates | Ranked list with ID, URL, title, channel, duration and reason |
| TC-04 | FR-1.4 | `test_similarity.py::test_rank_by_metadata_similarity_orders_relevant_items_first` | Related and unrelated candidates | Related items ranked first by TF-IDF cosine similarity |
| TC-05 | FR-1.6 | `test_provider.py::test_get_video_metadata_missing_raises_not_found` | Non-existent video | Structured not-found error |
| TC-06 | FR-1 (system) | `test_e2e_mcp.py::test_e2e_protocol_and_similar_videos` | MCP `initialize`, `tools/list`, `tools/call` over stdio | Protocol handshake succeeds and ranked videos are returned |
| TC-07 | FR-2.1 | `test_provider_extended.py::test_channel_resolution_accepts_supported_urls_and_aliases` | `@handle`, `/channel/UC…`, `/c/` and `/user/` URLs | Resolved to a channel ID |
| TC-08 | FR-2.3, FR-2.4 | `test_server.py::test_similar_channels_rank_uses_channel_title_and_description` | Candidate channels | Ranked by title and description, each with a reason |
| TC-09 | FR-2.5 | `test_server.py::test_similar_channels_invalid_and_not_found_are_structured_and_cached_results_cost_nothing` | Invalid and unknown channel | `INVALID_CHANNEL_ID` / `CHANNEL_NOT_FOUND`, no quota spent |
| TC-10 | FR-2 (system) | `test_e2e_mcp.py::test_e2e_similar_channels` | MCP call over stdio | Ranked channels returned |
| TC-11 | FR-3.2, FR-3.5 | `test_server.py::test_get_recommendations_uses_authorized_collections_and_never_watch_history` | Liked videos, subscriptions, playlists | Recommendations with reasons; `watch_history_used: false` |
| TC-12 | FR-3.1, FR-3.6 | `test_oauth_auth.py::test_server_prompts_reauthorization_for_expired_or_revoked_tokens` | Expired (`invalid_grant`) and revoked token | `AUTH_REQUIRED` with the re-authorize command |
| TC-13 | FR-3, FR-4.5 | `test_e2e_mcp.py::test_e2e_recommendations_partial_collection` | One collection unavailable | Result still returned; missing collection labelled |
| TC-14 | FR-4.1, FR-4.2 | `test_analytics.py::test_engagement_metrics_use_upload_dates_and_report_empty_data` | Library fixture | Top channels, categories and duration preferences |
| TC-15 | FR-4.3 | `test_analytics.py::test_date_trends_by_month_use_activity_dates_not_upload_dates` | Playlist and subscription dates | Trends use activity dates; `publishedAt` only for content trends |
| TC-16 | FR-4.4 | `test_analytics.py::test_period_comparison_requires_complete_saved_snapshots` | Saved snapshots cover only part of the period | Comparison marked `incomplete` with an explanation |
| TC-17 | FR-4 (system) | `test_e2e_mcp.py::test_e2e_engagement_analysis` | MCP call over stdio | Summary and snapshot returned |
| TC-18 | FR-5.1, FR-5.2 | `test_server.py::test_playlist_proposal_reports_duration_constraints_and_formatted_output` | Topic, total duration, maximum video length | Every video within the limit; total within budget |
| TC-19 | FR-5.2 | `test_duration_parsing.py` (62 cases) | ISO-8601 durations incl. hours, days, malformed | Correct seconds, or `None` for invalid input |
| TC-20 | FR-5.3 | `test_server.py::test_playlist_proposal_enforces_confirmed_language_metadata` | Candidates with and without language metadata | Only videos whose language is confirmed are included |
| TC-21 | FR-5.4 | `test_server.py::test_playlist_proposal_excludes_shorts_and_ultra_short_clips` | Shorts and clips under 120 s | Excluded, with the reason reported |
| TC-22 | FR-5.6 | `test_server.py::test_id_only_confirmation_creates_playlist_from_stored_proposal` | `proposal_id` + `confirmed=true` | Playlist created from the server-stored proposal |
| TC-23 | FR-5.7, BR-5 | `test_e2e_mcp.py::test_e2e_playlist_channel_required` | Account without a YouTube channel | `CHANNEL_REQUIRED`; success is not claimed |
| TC-24 | FR-5.8 | `test_provider_extended.py::test_nontransient_video_failure_reports_partial_playlist_completion` | One video insert fails | Added and failed counts reported |
| TC-25 | FR-5.9 | `test_security.py::test_unconfirmed_playlist_does_not_mutate_state` | Proposal never confirmed | No write to the account |
| TC-26 | FR-5 (system) | `test_e2e_mcp.py::test_e2e_playlist_confirmation_and_creation` | Propose then confirm over stdio | Playlist created only after confirmation |

### 5.2 Safety, security and quota (negative)

| TC | Requirement | Test function | Expected result |
| :--- | :--- | :--- | :--- |
| TC-27 | NFR-SAFE-1, NFR-SAFE-2 | `test_server.py::test_proposal_id_without_explicit_true_confirmation_never_writes` | `confirmed` missing, false or non-boolean never writes |
| TC-28 | NFR-SEC-6 | `test_server.py::test_id_only_confirmation_cannot_be_replayed` | Second confirmation of the same proposal is rejected |
| TC-29 | NFR-SEC-6 | `test_server.py::test_id_only_confirmation_rejects_expired_proposal` | Proposal older than 15 minutes is rejected |
| TC-30 | NFR-SEC-6 | `test_server.py::test_id_only_confirmation_rejects_another_connection_and_keeps_owner_proposal` | Another MCP connection cannot confirm the proposal |
| TC-31 | FR-5.6, NFR-SEC-6 | `test_server.py::test_full_payload_confirmation_still_works_and_tampering_is_still_rejected` | Modified proposal is rejected |
| TC-32 | FR-5.6 | `test_server.py::test_id_only_confirmation_writes_server_copy_not_client_copy` | The server's stored copy is written, never the client's |
| TC-33 | NFR-SEC-5 | `test_server.py::test_untrusted_candidate_text_is_inert_and_does_not_confirm_playlist` | Injection text in titles and descriptions cannot confirm or write |
| TC-34 | NFR-SEC-1 | `test_oauth_auth.py::test_default_authorization_requests_exactly_readonly_scope` | Default grant is `youtube.readonly` only |
| TC-35 | NFR-SEC-1 | `test_oauth_auth.py::test_read_only_token_reads_but_rejects_playlist_writes` | Write needs the separate `--write` grant |
| TC-36 | NFR-SEC-2 | `test_provider_extended.py::test_tool_error_output_contains_no_secret_or_request_url` | Errors never contain the API key or request URL |
| TC-37 | NFR-SEC-2 | `test_provider_extended.py::test_fake_oauth_access_token_is_redacted` | OAuth access tokens are redacted |
| TC-38 | BR-4, TQ-6 | `test_e2e_mcp.py::test_e2e_quota_rejected_before_any_api_call` | Over-budget request rejected with zero API requests sent |
| TC-39 | BR-4, NFR-PERF-2 | `test_quota.py::test_concurrent_reservations_cannot_spend_the_same_remaining_quota` | 8 parallel 60-unit reservations on a 100-unit budget: exactly one succeeds |
| TC-40 | §6.1 | `test_quota.py::test_usage_resets_at_pacific_midnight_while_running` | Daily usage resets at Pacific midnight, like YouTube's quota |
| TC-41 | NFR-PERF-3 | `test_server.py::test_similar_channels_cache_does_not_reserve_quota_twice` | Cached repeat request costs no quota |
| TC-42 | TQ-4 | `test_provider_extended.py::test_api_quota_and_rate_limit_errors_have_distinct_codes` | `QUOTA_EXCEEDED` and `RATE_LIMITED` are distinct |
| TC-43 | NFR-SEC-4 | `test_server.py::test_unsupported_or_malformed_language_is_rejected_before_quota_or_search` | Invalid language rejected before any quota or search |
| TC-44 | NFR-PERF-1 | `test_provider_extended.py::test_configured_timeout_is_used_for_api_key_and_oauth_transports`, `::test_invalid_configured_request_timeout_is_rejected` | Both transports use the configured timeout; malformed, non-positive, or non-finite values are rejected |
| TC-45 | FR-5.3 | `test_server.py::test_language_constraint_rejects_audio_language_conflicting_with_metadata` | Audio language takes precedence over conflicting metadata language |
| TC-46 | FR-3.2, FR-3.3 (D-08) | `test_analytics.py::test_interest_keywords_are_ranked_by_frequency_without_noise`, `test_server.py::test_recommendation_search_query_uses_most_frequent_interests` | Interest keywords and the recommendation search query are ordered by frequency, without stop words, numbers or URL text |
| TC-47 | FR-1.4 (D-09) | `test_similarity.py::test_metadata_text_includes_category_name_from_id_or_name`, `::test_shared_category_name_raises_similarity_when_other_text_is_equal`, `test_server.py::test_similar_videos_ranks_candidates_with_batched_tags_and_category` | Title, description, tags and category name form the TF-IDF text; candidates get tags and category in one `videos.list` call before ranking |
| TC-48 | FR-1.3 (D-09) | `test_server.py::test_similar_videos_candidate_pool_is_configurable_and_bounded` | `max_candidates` (1–50) sets the candidate count; invalid values are rejected before any call |
| TC-49 | FR-4.1 | `test_analytics.py::test_top_categories_report_readable_names_and_tolerate_unknown_ids` | Top categories show a readable name; unknown IDs give `null` |
| TC-50 | §2.5, BR-4 (D-10) | `test_quota.py::test_search_list_daily_call_bucket_is_tracked_separately_from_units`, `::test_default_search_bucket_is_one_hundred_calls_per_day`, `test_server.py::test_search_list_daily_limit_rejects_before_any_api_call` | The separate 100-calls-per-day `search.list` bucket is tracked and enforced before any API call |
| TC-51 | FR-5.5, NFR-PERF-2 (D-10) | `test_server.py::test_playlist_proposal_reserves_planned_calls_before_first_api_call`, `::test_playlist_proposal_refunds_unused_lookups_after_review` | A proposal reserves the search and all candidate lookups before the first call and refunds unused lookups |
| TC-52 | §6.1 (D-10) | `test_quota.py::test_sqlite_ledger_records_remaining_budget_and_search_calls_across_restart`, `::test_sqlite_ledger_from_older_schema_is_upgraded_in_place` | Ledger rows store method, cost, time, search calls and remaining budget; older ledgers are upgraded |
| TC-53 | FR-3.3 (D-11) | `test_server.py::test_recommendations_search_narrows_when_a_query_finds_nothing` | The search narrows from 5 to 2 keywords only when nothing new is found; only sent searches are charged |
| TC-54 | BR-4 (D-12) | `test_server.py::test_recommendations_without_interests_refund_both_search_reservations` | With no keywords, no search is sent or charged |
| TC-55 | NFR-SEC-3 (D-13) | `test_provider_extended.py::test_rejected_access_token_is_refreshed_and_request_retried` | A 401 refreshes the token once and retries |
| TC-56 | BR-1, FR-5 (D-14) | `test_demo_runner.py::test_confirmed_creation_requires_approval_of_the_shown_proposal` | The demo runner writes only after `yes` to the shown proposal |
| TC-57 | FR-1.6 (D-15) | `test_server.py::test_invalid_video_id_error_names_its_code` | Invalid video ID errors carry `INVALID_VIDEO_ID` |

### 5.3 Live API (TQ-5)

| TC | Test function | Expected result |
| :--- | :--- | :--- |
| TC-L1 | `test_live_l1_credential_and_metadata_normalization` | Real video metadata is fetched and normalised |
| TC-L2 | `test_live_l2_similar_videos` | Real similar-video ranking (FR-1) |
| TC-L3 | `test_live_l3_similar_channels` | Real similar-channel ranking (FR-2) |
| TC-L4 | `test_live_l4_nonexistent_video_maps_to_not_found` | Real not-found error is mapped correctly (FR-1.6) |
| TC-L5 | `test_live_l5_playlist_preview_is_constrained_and_never_writes` | Real proposal respects constraints and writes nothing (FR-5) |
| TC-L6 | `test_live_l6_actual_units_stay_within_cap` | Total units used stay within the 500-unit cap |

## 6. Execution results

### 6.1 Final offline suite (2026-12-04)

Commands: `python -m compileall src tests` and `pytest -v` (Windows, Python 3.13.1).

| Result | Count |
| :--- | ---: |
| Passed | 323 |
| Failed | 0 |
| Skipped | 6 (the live tests in `test_live_api.py`; skipped by design without `VIDORA_LIVE_TESTS=1`) |
| Duration | 30.27 s |

Re-run after the D-08 to D-10 requirement fixes. Before the fixes the suite was 309 passed, 6 skipped; the 14 new regression tests (TC-46 to TC-52) each fail on the previous code. A duplicated definition of `test_language_constraint_rejects_audio_language_conflicting_with_metadata`, which hid the first copy, was removed; the remaining test is unchanged.

Bytecode compilation completed successfully. `git diff --check` reported no whitespace errors; it noted LF-to-CRLF conversion warnings in pre-existing Obsidian workspace files.

The same suite runs on every push and pull request in GitHub Actions (`offline-pr-checks` job), together with a build step (`python -m compileall`), a lint step (`ruff check src tests --select E9,F63,F7,F82,F811`), SKILL.md frontmatter validation, a brain wikilink check and a secret scan (SRS 6.3).

### 6.2 Live suite (2026-12-02; re-run 2026-12-04)

Re-run on 2026-12-04 after the D-08 to D-10 fixes: 10 passed within the 500-unit cap (API key only, no OAuth, no writes).

Command: `VIDORA_LIVE_TESTS=1 VIDORA_LIVE_QUOTA_CAP=500 python -m pytest tests/test_live_api.py -v`, with a real API key and no OAuth token.

| Result | Count |
| :--- | ---: |
| Passed | 10 / 10 (6 live calls + 4 guard tests) |
| Failed | 0 |
| Quota cap | 500 units, enforced by `test_live_l6_actual_units_stay_within_cap` |

### 6.3 Stage 4 live tool verification (2026-12-04)

The sanitized report is `logs/2026-12-04-stage4-live.json` (ignored by Git). These were live calls through Vidora's registered tool handlers and official YouTube Data API v3 provider; MCP stdio protocol behavior is separately covered by the offline system tests.

| Tool / check | Live result |
| :--- | :--- |
| `get_similar_videos` for `jNQXAC9IVRw` | Completed; 3 ranked results |
| `get_similar_videos` for `aqz-KE-bpKQ` | Completed; 3 ranked results |
| `get_similar_channels` for `@GoogleDevelopers` | Completed; 3 ranked results |
| `analyse_library` | Completed; 136 items; liked videos, subscriptions and playlist videos available; no previous snapshot existed for comparison |
| `get_recommendations` | Completed with 0 ranked recommendations from the available collections |
| `create_constrained_playlist` preview | Awaiting confirmation; no playlist write attempted |

The first live English preview exposed D-07: YouTube returned conflicting language fields for one candidate (`defaultLanguage=en-GB`, `defaultAudioLanguage=hi`), and the previous filter accepted it. The filter now prioritizes audio language; the regression test passed, and a fresh live preview rejected that candidate. The final preview selected 7 videos totaling 89.78 minutes under a 90-minute budget, with 6 constraint notes. The proposal remains unconfirmed.

OAuth was refreshed in memory for the read-only live calls; the saved token file was not written. The report was checked for secret-named fields, credential-shaped strings, and configured secret values; none were found. No playlist creation or account write was performed.

### 6.3.1 Live MCP client end-to-end run after the D-08 to D-10 fixes (2026-12-04)

A real MCP `ClientSession` started `python -m src.server` over stdio with the local `.env` (API key and the saved OAuth token) and called every tool against the official YouTube Data API v3. Personal-library results were recorded as statuses and counts only. No playlist was confirmed.

| Check | Result |
| :--- | :--- |
| Tools and resources listed (6 tools, 2 resources) | PASS |
| FR-1 `get_similar_videos` (MIT 6.824 Lecture 1 URL, `top_k=5`): 5 ranked lecture videos, each with URL, channel, duration, category and reason | PASS |
| FR-1.3 `max_candidates=15` | PASS |
| FR-1.6 invalid video input rejected with an MCP error | PASS |
| FR-2 `get_similar_channels` (`@mitocw`): 5 ranked channels with reasons | PASS |
| FR-2.5 unknown channel ID reported as `CHANNEL_NOT_FOUND` | PASS |
| FR-3 `get_recommendations`: `completed`, 5 recommendations, all with a reason, all three collections available, `watch_history_used=false` (the earlier run returned 0; D-08) | PASS |
| FR-4 `analyse_library`: `completed`; first comparison `not_performed` (no earlier snapshot), second comparison `completed` (FR-4.4) | PASS |
| FR-5 proposal (Distributed Systems lectures, 60 min, max 20 min, English): 7 videos, 56.97 min, 43 constraint notes, `awaiting_confirmation` | PASS |
| NFR-SEC-6 forged `proposal_id` with `confirmed=true` rejected | PASS |
| `vidora://quota/status`: 763 units and 6 of 100 `search.list` calls used for the whole run | PASS |
| DM-1 `delete_user_data`: 2 snapshots and 1 pending proposal deleted | PASS |
| **Total** | **14/14 PASS** |

**`video-to-playlist` skill, live end to end (SK-1, FR-5 write), 2026-12-04.** Through the same kind of MCP client session: metadata-labelled overview of the MIT 6.824 Lecture 1 seed, 5 similar videos (FR-1), then a proposal for "Raft consensus algorithm explained" (45 min total, 20 min per video, English) with 6 videos from 6 channels totalling 44.12 min and 23 excluded candidates with reasons. After the team member explicitly approved that exact `proposal_id`, confirmation returned `completed`, 6 added and 0 failed. A read-only `playlists.list` check confirmed a **private** playlist with 6 items, and replaying the same confirmation was rejected (`Confirmation rejected: missing or unrecognized proposal_id`, NFR-SEC-6). Result: PASS.

Re-run after the D-11 to D-16 fixes (2026-12-04, Windows, Python 3.12.6): offline suite 333 passed, 6 skipped; live suite 10 passed within the 500-unit cap. A live `get_recommendations` call returned 5 recommendations where the previous code returned 0.

### 6.4 Requirement coverage summary

| Requirement group | Covered by | Status |
| :--- | :--- | :--- |
| FR-1 Similar videos | TC-01–06, TC-47, TC-48, TC-L1, TC-L2, TC-L4 | Pass |
| FR-2 Similar channels | TC-07–10, TC-L3 | Pass |
| FR-3 Recommendations | TC-11–13, TC-46, TC-53, TC-54 | Pass |
| FR-4 Library analysis | TC-14–17, TC-49 | Pass |
| FR-5 Constrained playlist | TC-18–26, TC-45, TC-51, TC-L5 | Pass |
| NFR-SAFE / NFR-SEC | TC-27–37, TC-43 | Pass |
| NFR-PERF-1 Request timeout | TC-44 | Pass |
| BR-4 / NFR-PERF quota and cache | TC-38–42, TC-50–52, TC-L6 | Pass |

## 7. Skill evaluation results (TQ-7)

### 7.1 `local-check` (SK-2.4), final run 2026-12-04

| Step | Command | Result |
| :--- | :--- | :--- |
| 1. Build | `python -m compileall src tests` and `python -c "import src.server"` | PASS |
| 2. Test | `pytest -v` | PASS (323 passed, 6 skipped) |
| 3. Server start | MCP server started over stdio by `tests/test_e2e_mcp.py` | PASS |
| 4. Read-only call | `get_similar_videos` over MCP against the fake YouTube backend | PASS |
| 5. Report | PASS or FAIL printed for each step | PASS |

### 7.2 `video-to-playlist` (SK-1)

The skill's steps map onto tools whose behaviour is verified by tests:

| Skill step | Requirement | Verified by | Result |
| :--- | :--- | :--- | :--- |
| 1. Summarise the seed video from metadata | SK-1.1, SK-1.2 | TC-03, TC-L1 | Tool metadata available; agent summary is a manual skill step |
| 2. Find similar videos | SK-1.3 | TC-03, TC-06, TC-L2 | PASS (tool behaviour) |
| 3. Propose a constrained playlist | SK-1.3 | TC-18–21, TC-L5 | PASS (tool behaviour) |
| 4. Short analysis of the proposal | SK-1.6 | Proposal output fields checked in TC-18 | Tool output is checked; agent analysis requires manual evaluation |
| 5. Ask for explicit confirmation, then create | SK-1.4, SK-1.5 | TC-22, TC-26–33 | PASS (confirmation and write-gate behaviour) |
| 6. Report the outcome, including partial results | SK-1.6, FR-5.8 | TC-24 | PASS (tool result fields); agent summary requires manual evaluation |

The Stage 4 live run completed the metadata overview, similarity search, and proposal analysis. It stopped before confirmation and playlist creation because no user approval was given for the exact proposal; see [stage-4-review.md](../brain/projects/stage-4-review.md).

### 7.3 Second Brain and common skills (SK-2.1 to SK-2.5)

| Skill | Check | Result |
| :--- | :--- | :--- |
| `brain-ingest`, `brain-refine`, `brain-query`, `local-check` | SKILL.md frontmatter valid (CI step) | PASS |
| `brain-refine` (SK-2.2) | Wikilink check across `brain/`: no unresolved links (CI step) | PASS |
| `brain-ingest` (SK-2.1) | Every brain change recorded in `brain/log.md` | PASS |
| `brain-query` (SK-2.3) | Answered why quota is rejected before API calls using `[[quota-concurrency-and-budgeting]]` and `[[youtube-api-quotas]]` | PASS (Stage 4 review) |
| `brain-query` (SK-2.3), live run 2026-12-04 | "How is BR-4 enforced?" answered from `[[quota-concurrency-and-budgeting]]` → ADR-003 → `src/quota.py` `reserve_usage` → 5 cited tests, which were run and passed | PASS |
| `local-check` (SK-2.4), live run 2026-12-04 | Build, offline tests (323 passed, 6 skipped), stdio server start and read-only `get_similar_videos` | PASS (5/5) |
| SB-3 citations | Every ADR and every `SKILL.md` cites at least one existing brain note | PASS |
| All skills (SK-2.5) | Stored as Agent Skills format `SKILL.md` files | PASS |

## 8. How to reproduce

```powershell
.venv\Scripts\Activate.ps1
python -m compileall src tests
python -m pytest -v
# Live tests (uses up to 500 quota units of your API key; read-only, no OAuth):
$env:VIDORA_LIVE_TESTS = "1"; $env:VIDORA_LIVE_QUOTA_CAP = "500"
python -m pytest tests/test_live_api.py -v -rs
```
