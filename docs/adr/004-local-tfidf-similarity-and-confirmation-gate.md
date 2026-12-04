# ADR-04: Local TF-IDF Similarity and Playlist Confirmation Gate

## Status
Accepted

## Context
Vidora ranks similar videos locally from metadata and curates constrained educational playlists before performing account write operations. As analyzed in [[cosine-similarity-tfidf]] and [[playlist-constraint-algorithm]], ranking should remain deterministic and metadata-based, while playlist creation requires strict confirmation and safe handling of constraints and partial failures.

## Decision
1. **Local Metadata Similarity:** Implement TF-IDF vectorization and cosine similarity ranking in `src/similarity.py` using available textual metadata fields without fabricating values or relying on popularity metrics.
2. **Constraint & Confirmation Discipline:** Enforce duration and length constraints deterministically, surface any unmet constraints clearly, and require explicit server-verified user confirmation before creating playlists or inserting items.
3. **Language Evidence:** For a requested language, prefer the official audio-language metadata; use the video's default metadata language only when audio language is absent. Conflicting metadata must not be treated as confirmation, as documented in [[playlist-constraint-algorithm]].

## Consequences
* **Positive:** Produces reproducible similarity rankings offline; prevents unintended playlist writes or silent constraint violations.
* **Negative:** Metadata-only TF-IDF relies on descriptive text quality in titles, descriptions, and tags, and requires careful state tracking across confirmation steps.
