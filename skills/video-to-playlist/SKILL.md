---
name: video-to-playlist
description: Guides end-to-end curation from a seed video through similar videos, constrained playlist proposal, explicit confirmation, creation, and summary.
---

# video-to-playlist Skill

## Workflow
1. **Summarize Seed Video:** Retrieve and summarize normalized metadata for the source video.
2. **Find Similar Videos (FR-1):** Rank candidate videos locally using metadata similarity.
3. **Propose Constrained Playlist (FR-5):** Apply duration budget and per-video length limits, surface unmet constraints, and present the proposal for explicit user confirmation.
4. **Confirm & Create:** Execute playlist creation and item insertion only after explicit confirmation matching the proposal, handling partial/uncertain results safely.
5. **Summarize Outcome:** Present a concise summary of included items, duration, and any remaining constraints.
