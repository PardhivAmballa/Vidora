# Changelog

All notable changes to Vidora are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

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

[1.0.0]: https://github.com/PardhivAmballa/Vidora/releases/tag/v1.0.0
