# Vidora Software Requirements Specification (SRS)

## 1. Functional Requirements
- **FR-1 (Similar Videos):** Given a video URL or ID, return a ranked list of similar videos computed locally from video metadata.
- **FR-2 (Similar Channels):** Given a channel URL, handle, or ID, return a ranked list of similar channels from normalized channel metadata.
- **FR-3 (Recommendations):** Recommend videos based on authorized user liked videos, subscriptions, and playlists.
- **FR-4 (Engagement Analysis):** Analyze user liked videos, subscriptions, and playlists across top channels/categories, trends over time, duration preferences, and period comparisons.
- **FR-5 (Playlist Creation):** Propose a constrained playlist (topic, total duration, maximum video length, language) and execute creation/item insertion only after explicit user confirmation.

## 2. Non-Functional Requirements
- **NFR-PERF-1:** Local TF-IDF similarity scoring runs offline without external network calls.
- **NFR-PERF-2:** Pre-flight quota accounting enforces daily budget limits and safety reserves before external API requests.
- **NFR-SEC-1:** No API keys, OAuth tokens, client secrets, or personal user data are stored in source files, fixtures, or logs.
- **NFR-SEC-2:** Playlist creation requires explicit user confirmation bound to the reviewed proposal.

## 3. Agent Skill Requirements
- **SK-1 (`brain-ingest`):** Ingests notes into PARA folders with wikilinks and activity logging.
- **SK-2 (`brain-refine`):** Organizes PARA notes, merges duplicates, repairs wikilinks, and logs maintenance.
- **SK-3 (`brain-query`):** Queries Second Brain notes for grounded technical context.
- **SK-4 (`local-check`):** Verifies build, tests, server startup, one read-only check, and reports pass/fail per step.
- **SK-5 (`video-to-playlist`):** Guides seed video summary, similar video ranking, constrained playlist proposal, confirmation, creation, and summary.
