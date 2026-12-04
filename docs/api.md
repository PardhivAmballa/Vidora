# Vidora MCP Tool Reference and Troubleshooting

Developer API documentation for the Vidora MCP server (SRS §2.6, SE-7). Vidora is an MCP server over stdio (`python -m src.server`), not a REST API, so this page documents each MCP tool's inputs, outputs and errors instead of an OpenAPI file. Input schemas below are the ones the server returns from `tools/list`.

All tools return one JSON text block. Invalid arguments are rejected **before** any quota is reserved or any YouTube call is made; they come back as a JSON-RPC error with a message that names the bad parameter. Every successful discovery response also includes a `quota` object (see `vidora://quota/status`).

## Tools

### `get_similar_videos` (FR-1, read)

| Input | Type | Required | Rules |
| :--- | :--- | :--- | :--- |
| `video_id` | string | yes | Video ID or a watch, `youtu.be`, embed or shorts URL |
| `top_k` | integer | no | 1–25, default 5 |
| `max_candidates` | integer | no | 1–50, default `max(2 * top_k, 10)` (FR-1.3) |

**Output:** `source_video_id`, `source_video_url`, `source_video`, `similar_videos[]`, `summary` (`returned_count`, `top_k`), `quota`. Each similar video has `video_id`, `url`, `title`, `channel_title`, `duration_formatted`, `duration_seconds`, `category_id`, `similarity_score`, `rank` and `reason`. Ranking is TF-IDF cosine similarity over title, description, tags and category name (FR-1.4); popularity numbers are never used (BR-7).

**Errors:** invalid ID (`INVALID_VIDEO_ID`), private or deleted video (`VIDEO_NOT_FOUND` / `NOT_FOUND`), quota (`Quota check failed: …`, `QUOTA_EXCEEDED`), `TIMEOUT`, `RATE_LIMITED`.

**Quota:** 1 (source) + 100 (search) + 1 (batched candidate lookup) + `top_k` units, and 1 `search.list` call.

### `get_similar_channels` (FR-2, read)

| Input | Type | Required | Rules |
| :--- | :--- | :--- | :--- |
| `channel_id` | string | yes | Channel ID (`UC…`), `@handle`, channel URL or a name |
| `top_k` | integer | no | 1–25, default 5 |

**Output:** `source_channel_id`, `source_channel_url`, `source_channel_title`, `similar_channels[]` (`channel_id`, `url`, `title`, `similarity_score`, `rank`, `reason`), `summary`, `quota`.

**Errors** (returned as `{"status": "error", "code": …}`): `INVALID_CHANNEL_ID`, `CHANNEL_NOT_FOUND`; `{"status": "quota_exceeded", "code": "QUOTA_EXCEEDED"}`.

**Quota:** about 103 units and 1 `search.list` call; a free-text name needs a second search (2 calls).

### `get_recommendations` (FR-3, read, OAuth)

| Input | Type | Required | Rules |
| :--- | :--- | :--- | :--- |
| `top_k` | integer | no | 1–25, default 5 |

**Output:** `status` (`completed` or `partial_data`), `recommendations[]` (video fields plus `reason`), `collection_availability` (`liked_videos`, `subscriptions`, `playlist_videos`: `available`, `empty` or `unavailable`), `collection_errors`, `summary`, `watch_history_used: false`. Interests are the most frequent meaningful words in the user's liked videos, subscriptions and playlists (FR-3.2); candidates already in the library are excluded. The search uses the top 5 interest keywords and, if that finds nothing new, searches once more with the top 2.

**Quota:** about 135 units and 1 `search.list` call at the default `top_k`; the fallback search adds 100 units and 1 call. Large libraries add 1 unit per extra page read.

**Errors:** `{"status": "authorization_required", "code": "AUTH_REQUIRED", "next_step": …}` when the token is missing, expired or revoked (FR-3.6).

### `analyse_library` (FR-4, read, OAuth)

| Input | Type | Default | Meaning |
| :--- | :--- | :--- | :--- |
| `include_liked`, `include_subscriptions`, `include_playlists` | boolean | true | Collections to read |
| `compare_to_previous` (aliases `compare_snapshots`, `compare_periods`) | boolean | false | Compare with the previous snapshot Vidora saved in this session |
| `period_days` | integer 1–365 | 30 | Length of each compared period |

**Output:** `analysis` with `top_channels`, `top_categories` (`category_id`, `category_name`, `count`), `duration_preferences` (average and ranges), `publish_trends` (by upload month; never treated as the like or save date), `period_comparison`, `date_period_comparison`, `data_availability`, `watch_history_note`. A comparison reports `not_performed` with the reason when no earlier snapshot covers the period (FR-4.4, FR-4.6).

**Errors:** `AUTH_REQUIRED` as above.

### `create_constrained_playlist` (FR-5, read then write)

**Stage 1, propose (no write):** `topic` (string, required), `total_duration_minutes` (integer, required, an upper limit), `max_video_length_minutes` (integer, optional), `language` (optional: a code such as `en`, `pt-BR`, or one of English, French, Spanish, German, Hindi, Telugu, Tamil, Japanese).

Output: `status: "awaiting_confirmation"`, `proposal_id`, `expires_at` (15 minutes), `proposal` (`selected_videos[]` with duration and `selection_reason`, `selected_duration_minutes`, `constraint_notes[]` listing every excluded candidate and why), `summary`.

**Stage 2, confirm (write):** `proposal_id` and `confirmed: true`, only after the user approves that exact proposal. Optional `proposal` must match the stored copy exactly.

Output `status`: `completed`, `partially_completed` (with `added_count` and `failed_count`, FR-5.8), `uncertain` (the playlist was re-read before reporting, FR-5.10), `channel_required`, `quota_exceeded` or `error`.

**Rejected:** unknown, expired, reused or edited proposals; `confirmed` other than the boolean `true`; a confirmation from a different MCP connection (NFR-SEC-6).

**Quota:** the proposal reserves 100 (search) + 50 lookups before the first call and refunds unused lookups; confirmation reserves 50 (playlist) + 102 per video (insert and verification, with one safe retry).

### `delete_user_data` (DM-1)

No inputs. Deletes this MCP session's saved library snapshots and pending proposals and returns `status: "deleted"` with the counts. The shared cache holds only public metadata, so no user library data remains.

## Resources

| URI | Content |
| :--- | :--- |
| `vidora://quota/status` | `daily_limit`, `used_quota`, `remaining_quota`, `safety_reserve`, `search_calls_per_day`, `search_calls_used`, `search_calls_remaining`, `sqlite_enabled`, `quota_day` |
| `vidora://playlist/proposal` | The calling session's newest pending proposal and its status; read-only |

## Troubleshooting

| Symptom | Cause | What to do |
| :--- | :--- | :--- |
| `MISSING_API_KEY` | `YOUTUBE_API_KEY` is not set | Add it to `.env` (see README §7) and restart the server |
| `AUTH_REQUIRED` / `authorization_required` | No token, or it expired or was revoked. Testing-mode refresh tokens expire after 7 days | Run `python -m src.oauth_auth --authorize` (add `--write` before confirming a playlist), then retry |
| `AUTH_REQUIRED` on confirm, with a `--write` next step | The token has only the read-only scope | Run `python -m src.oauth_auth --authorize --write` and confirm the same proposal again (it stays pending) |
| `channel_required` / `CHANNEL_REQUIRED` | The Google account has no YouTube channel (`youtubeSignupRequired`) | Create a YouTube channel for the account, then confirm a new proposal |
| `Quota check failed` / `QUOTA_EXCEEDED` | The daily 10,000 units (minus the 500 safety reserve) or the 100 `search.list` calls are used up | Wait for the reset at midnight Pacific time; check `vidora://quota/status` |
| `RATE_LIMITED` or `TIMEOUT` | YouTube throttled or did not answer in `YOUTUBE_API_TIMEOUT_SECONDS` (default 30) | Retry later; read calls are already retried a limited number of times |
| `Confirmation rejected: …` | The proposal expired (15 minutes), was already used, was edited, or came from another connection | Create a new proposal and approve it |
| Inspector shows an error for `prompts/list` | Vidora exposes tools and resources only | Expected (N-01 in `docs/defects.md`) |
