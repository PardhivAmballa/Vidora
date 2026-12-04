# Vidora Software Requirements Specification (SRS)

The [Wizards SRS PDF](Wizards_SRS.pdf) is the authoritative course baseline. This Markdown
summary keeps its requirement identifiers so the testing and traceability documents use the
same numbering.

## 1. Functional Requirements
- **FR-1 (Similar Videos):** Given a video URL or ID, return a ranked list of similar videos computed locally from video metadata.
- **FR-2 (Similar Channels):** Given a channel URL, handle, or ID, return a ranked list of similar channels from normalized channel metadata.
- **FR-3 (Recommendations):** Recommend videos based on authorized user liked videos, subscriptions, and playlists.
- **FR-4 (Engagement Analysis):** Analyze user liked videos, subscriptions, and playlists across top channels/categories, trends over time, duration preferences, and period comparisons.
- **FR-5 (Playlist Creation):** Propose a constrained playlist (topic, total duration, maximum video length, language) and execute creation/item insertion only after explicit user confirmation.

## 2. Non-Functional Requirements, Business Rules, and Data Management
- **NFR-PERF-1..4:** Use configurable API timeouts, reserve quota before API calls, cache repeated metadata reads when enabled, and rank a bounded candidate set.
- **NFR-SAFE-1..3:** Require explicit server-checked confirmation, treat unclear responses as non-confirmation, and report success only when confirmed by the API.
- **NFR-SEC-1..6:** Use minimum OAuth scopes; protect credentials; handle expired/revoked access; validate inputs; treat metadata as untrusted; and bind confirmation to the exact proposal, user, expiry, and one-time use.
- **NFR-QUAL-1..5:** Address reliability, maintainability, testability, usability, and deterministic correctness.
- **BR-1..7:** Restrict account operations to the authorised user, require confirmation, use the official YouTube Data API v3, preflight quota, require a channel for writes, use reviewed pull requests, and exclude popularity metrics from ranking.
- **DM-1..2:** Support deletion of Vidora-stored user data and document what is stored, why, and its retention.

## 3. Agent Skill Requirements
- **SK-1 (`video-to-playlist`):** Accept a seed video and constraints; present a metadata-labelled overview; find similar videos and propose a playlist; require explicit confirmation before FR-5; and provide a short analysis of total duration, topics, and channels.
- **SK-2.1 (`brain-ingest`):** Add material as notes and record each run in `brain/log.md`.
- **SK-2.2 (`brain-refine`):** Place notes in PARA, merge duplicates, and repair links.
- **SK-2.3 (`brain-query`):** Answer questions and draft documents from the Second Brain notes.
- **SK-2.4 (`local-check`):** Build, test, start the server, call one read-only tool, and report each step.
- **SK-2.5:** Store every skill as an Agent Skills format `SKILL.md`.

## 4. Engineering and Testing Requirements
- **SE-1..7:** Maintain the SRS; provide architecture/UML/ER design; link ADRs to brain notes; maintain task planning and requirement traceability; isolate external services behind provider interfaces; and provide user/developer documentation.
  The traceability matrix that SRS Appendix B.3 calls `docs/traceability-matrix.md` is kept as [`docs/traceability.md`](traceability.md), the file name used by the Stage 3 brief.
- **TQ-1..12:** Cover unit, integration, and MCP end-to-end tests; negative and security cases; offline CI plus separately budgeted live tests; quota preflight; skill evaluation; regression tests for defects; and deletion/uncertain-write behavior.
- **SB-1..6:** Maintain linked Second Brain notes, stage reviews, note citations from ADRs and skills, repository guidance, pull-request workflow, and team contributions.
