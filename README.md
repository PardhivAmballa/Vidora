# Vidora

Vidora is a Model Context Protocol (MCP) server for YouTube video and channel discovery, collection-based recommendations, library analysis, and user-confirmed playlist creation. It uses the official YouTube Data API v3 over HTTPS and local TF-IDF metadata similarity.

## MCP capabilities

### Tools

- `get_similar_videos` — rank videos by metadata similarity to a source video.
- `get_similar_channels` — resolve a channel ID, URL, or handle and rank similar channels.
- `get_recommendations` — recommend videos using authorized liked videos, subscriptions, and playlists. Vidora does not access or claim watch history.
- `analyse_library` — summarize authorized collections and optionally compare saved Vidora snapshots.
- `create_constrained_playlist` — prepare a constrained proposal, then create the playlist only after explicit confirmation of that exact proposal.
- `delete_user_data` — remove the current MCP session's in-memory snapshots and pending proposals.

### Read-only resources

- `vidora://quota/status` — current quota accounting.
- `vidora://playlist/proposal` — the current session's pending proposal and status.

## Setup

Use Python 3.10 or newer. From the repository root, install the dependencies:

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set the values in `.env`, or set equivalent environment variables in the process configuration used to launch Vidora:

```dotenv
YOUTUBE_API_KEY=your_youtube_data_api_v3_key
GOOGLE_OAUTH_CLIENT_SECRETS_FILE=C:\path\to\your\desktop-oauth-client.json
GOOGLE_OAUTH_TOKEN_FILE=C:\Users\you\AppData\Local\Vidora\oauth-token.json
VIDORA_SQLITE_PATH=C:\Users\you\AppData\Local\Vidora\vidora.sqlite
```

`.env` is a private local template: the Python process does not load it automatically. Ensure these variables are present in the environment of the MCP server process. `YOUTUBE_API_KEY` is used for public YouTube Data API discovery. An authorized Google account is required for library access and playlist writes.

### Authorize Google OAuth once

Configure `GOOGLE_OAUTH_CLIENT_SECRETS_FILE` with a Google OAuth Desktop-app client file, then run:

```powershell
python -m src.oauth_auth --authorize
```

Complete the browser flow using the Google account whose YouTube collections Vidora should read. The credentials are saved to `GOOGLE_OAUTH_TOKEN_FILE` or, if unset, to Vidora's per-user application data directory. Re-authorize if Google expires or revokes the grant.

### Run the MCP server

With the required environment variables set in the launch environment:

```powershell
python -m src.server
```

The server communicates over MCP stdio; configure the MCP client to launch this command from the repository root using the same environment.

## Local storage and privacy

When `VIDORA_SQLITE_PATH` is set to a non-empty path, Vidora creates its parent directory as needed and persists the quota ledger and public metadata cache in that SQLite database. When unset, quota accounting remains in process memory and metadata caching is disabled. User library collections are not written to this shared cache; analytics snapshots and pending proposals are held in memory and scoped to the MCP session.

Keep `.env`, OAuth client files, OAuth token files, and local databases private. Do not commit credentials, tokens, or real user data. Vidora ignores the common credential/token filename patterns and the local `secrets/` directory. Only the official YouTube Data API v3 is used; Vidora does not scrape YouTube or use unofficial APIs.

## Tests

Run the complete offline test suite from the repository root:

```powershell
python -m compileall src tests
pytest -v
```

Tests use mocks and fixtures and do not require live YouTube API credentials or OAuth tokens.

## Evaluator Demo & Logs

Run `run_vidora_demo.cmd` on Windows to choose an offline test, live discovery, OAuth, or full-demo mode. The same runner is available directly with `python -m src.demo_runner --offline`, `--links`, `--oauth-checks`, or `--all`; add `--authorize` only when you want to open the local OAuth browser flow, and `--confirm-playlist` to execute the two-step playlist creation flow. Recommendations and library checks require a valid OAuth grant. A browser authorization is normally needed only once, or again after a refresh token expires or is revoked.

Default live demo seed examples use two MIT 6.824 Distributed Systems lectures (`https://www.youtube.com/watch?v=cQP8WApzIQQ` and `https://www.youtube.com/watch?v=gA4YXUJX7t8`) and the playlist topic `"Distributed Systems and Operating Systems Lectures"` (`90` minutes total, `60` minutes max per video, English).

The runner writes a timestamped JSON report under `logs/` by default (or use `--output logs\my-report.json`). Reports are sanitized and the `logs/` directory and local CMD launcher are git-ignored. Playlist preview checks remain unconfirmed (`confirmed=False`) by default and never create or modify a YouTube playlist unless `--confirm-playlist` is explicitly passed.
