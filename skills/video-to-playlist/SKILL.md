---
name: video-to-playlist
description: Guides end-to-end curation from a seed video through similar videos, constrained playlist proposal, explicit confirmation, creation, and summary.
---

# video-to-playlist Skill

## Workflow
1. **Summarize Seed Video:** Retrieve and summarize normalized metadata for the source video.
2. **Find Similar Videos (FR-1):** Rank candidate videos locally using metadata similarity.
3. **Propose Constrained Playlist (FR-5):** Apply duration budget and per-video length limits, surface unmet constraints, and present the proposal for explicit user confirmation.
4. **Short Playlist Analysis:** Before asking for confirmation, briefly assess the proposed videos using available metadata: topic fit from titles/descriptions, item count, total duration, confirmed language, and constraint notes. Do not infer video contents beyond the metadata or silently change the proposal.
5. **Confirm & Create:** Present the exact analyzed proposal and its `proposal_id`. Only after the user explicitly approves that proposal, call `create_constrained_playlist` again with `proposal_id` and `confirmed=true` (resending the proposal object is optional; it must match exactly if sent). The proposal expires after 15 minutes and is single-use; if it expired or was rejected, generate and re-present a new proposal rather than reusing the old approval. Handle partial or uncertain results safely.
6. **Summarize Outcome:** Report the final included items, duration, creation status, and any remaining constraints.
