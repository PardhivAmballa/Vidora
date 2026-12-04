# Changelog

All notable changes to Vidora are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `run_vidora_demo.cmd` launcher, now tracked in the repository.

### Fixed
- Recommendations returned nothing for mixed interests (D-11) and kept unused search quota (D-12).
- OAuth retry after a rejected access token (D-13).
- Demo runner asks for approval of the shown proposal before creating a playlist (D-14).
- Invalid video IDs report their error code (D-15); the CI secret scan reads tracked files only (D-16).

## [1.0.2] - 2026-12-04

Stage 4 submission build: SDLC and documentation compliance, verified with live end-to-end checks.

### Added
- `docs/api.md`: MCP tool reference with inputs, outputs and errors, and a troubleshooting guide (SRS §2.6, SE-7).
- CI step validating brain note frontmatter (title and tags) next to the wikilink check (SDLC §4).
- Branching strategy and CI summary in the README.
- ai-session note for the pre-submission audit (SDLC §6).

### Changed
- Every skill cites at least one brain note (SB-3); four resource notes gained frontmatter; the inbox note has an index.
- ADR-003 and the quota note describe the two daily limits (D-10).
- Testing documentation records the live MCP client run of FR-1 to FR-5 (14/14) and live `local-check` and `brain-query` runs.

## [1.0.1] - 2026-12-04

Requirement-gap fixes from the pre-submission audit against the SRS and Project Statement.

### Added
- `get_similar_videos` accepts `max_candidates` (1–50) (FR-1.3).
- `search.list` daily call bucket (100 calls) tracked with the unit budget and shown in `vidora://quota/status` (SRS §2.5).
- `category_name` in `analyse_library` top categories (FR-4.1).
- CI build and lint (`ruff`) steps (SRS §6.3); PARA `inbox/`, `areas/` and `archive/` folders.
- Configurable API timeout `YOUTUBE_API_TIMEOUT_SECONDS` (D-06).

### Changed
- Similar-video ranking uses title, description, tags and category name; candidates get tags and category from one batched `videos.list` call (FR-1.4).
- Playlist proposals reserve the search and all candidate lookups before the first API call and refund unused lookups (FR-5.5, NFR-PERF-2).
- Ledger rows store `search_calls` and `remaining_budget`; older ledgers are upgraded in place (SRS §6.1).

### Fixed
- D-07: conflicting audio and metadata languages passed the language filter.
- D-08: the recommendation search query used alphabetical words instead of the user's main interests (FR-3).
- D-09, D-10: see `docs/defects.md`. A duplicated test definition that hid the first copy was removed.

## [1.0.0] - 2026-12-02

First release: the Stage 4 review build.

### Added
- MCP server over stdio (`python -m src.server`) with six tools and two read-only resources (`vidora://quota/status`, `vidora://playlist/proposal`).
- **FR-1** `get_similar_videos` and **FR-2** `get_similar_channels`: candidates from YouTube search, ranked locally with TF-IDF and cosine similarity on metadata, each result with a reason.
- **FR-3** `get_recommendations` from liked videos, subscriptions and playlists; watch history is never used.
- **FR-4** `analyse_library`: top channels, categories, duration preferences, activity trends, and comparisons against snapshots Vidora saved itself.
- **FR-5** `create_constrained_playlist`: proposal within total duration, per-video length and confirmed language; Shorts and clips under two minutes are excluded. The playlist is created only after `confirmed=true` for a single-use proposal from the same MCP session, within 15 minutes.
- Quota accounting (`src/quota.py`): pre-flight reservation with a safety reserve under a lock, daily reset at Pacific midnight, refunds when no request reached YouTube, and optional SQLite ledger and metadata cache (`VIDORA_SQLITE_PATH`).
- OAuth 2.0 with minimum scopes: `youtube.readonly` by default, `youtube` only with `--write`; expired or revoked tokens ask the user to log in again.
- Agent Skills: `video-to-playlist`, `local-check`, and `brain-ingest`, `brain-refine`, `brain-query` under `skills/brain/`.
- Test suite of 308 tests (unit, integration, MCP end-to-end, negative, security, opt-in live API) and GitHub Actions CI with SKILL.md validation, a brain wikilink check and a secret scan.
- Documentation: SRS, architecture with UML use-case, class, sequence, state and ER diagrams, ADR-01 to ADR-04, testing plan and results, defect log, traceability matrix, and the Obsidian Second Brain with stage review notes.
- Evaluator demo runner (`run_vidora_demo.cmd`, `python -m src.demo_runner`).

### Fixed
- D-01: public API errors were reported as `AUTH_REQUIRED`.
- D-02: Shorts and very short clips appeared in playlist proposals.
- D-03: unresolved wikilinks in the Second Brain.
- D-04: the server could not start on `main` because the modules it imports were not committed.
- D-05: `python -m src.oauth_auth --authorize` ignored `.env`.

Details and regression tests: `docs/defects.md`.

[1.0.2]: https://github.com/PardhivAmballa/Vidora/releases/tag/v1.0.2
[1.0.1]: https://github.com/PardhivAmballa/Vidora/releases/tag/v1.0.1
[1.0.0]: https://github.com/PardhivAmballa/Vidora/releases/tag/v1.0.0
