---
title: Metadata TF-IDF Similarity and Playlist Constraints
tags: [similarity, tf-idf, playlist, FR-1, FR-5]
status: reference
---

# Metadata TF-IDF Similarity and Playlist Constraints

## Overview
Notes on local metadata-driven similarity ranking and deterministic constraint checks for educational video discovery and playlist curation.

## Key Points
- Compute similarity locally from video and channel text metadata (title, description, channel title, tags) using TF-IDF and cosine similarity rather than relying on popularity metrics.
- Enforce duration budgets, per-video length caps, and deduplication explicitly during playlist assembly.
- Report unfulfilled constraints or partial capacity transparently instead of silently dropping rules.

## Related Notes
- [[cosine-similarity-tfidf]]
- [[playlist-constraint-algorithm]]
- [[stage-2-design-tracking]]
