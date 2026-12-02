---
title: Stage 4 Review and Demo Plan
tags: [project, review, stage-4, demo, release]
status: active
---

# Stage 4: Review and Demo Plan

Script for the live review: demonstrate FR-1 to FR-5 in an MCP client, run the product skill end to end, run `local-check` and `brain-query` live, walk one requirement from brain note to test, and tag the release.

## Before the demo

1. `.venv\Scripts\Activate.ps1`, then `python -m pytest -q`: expect all tests to pass.
2. `python -m src.oauth_auth --authorize --write` if the token is older than 7 days (Testing-mode refresh tokens expire; see [[oauth2-token-lifecycle]]).
3. Add Vidora to the MCP client (Claude Desktop `claude_desktop_config.json`): command `.venv\Scripts\python.exe`, args `-m src.server`, env `PYTHONPATH` set to the repository root. Restart the client and check that 6 tools are listed.
4. Check the quota: read `vidora://quota/status`. A full demo uses about 1,500 of the 10,000 daily units.

## 1. Live FR demo in the client

| FR | Prompt to type in the client | Show |
| :--- | :--- | :--- |
| FR-1 | "Find 5 videos similar to https://www.youtube.com/watch?v=cQP8WApzIQQ" | Ranked list with reasons |
| FR-2 | "Find channels similar to @mitocw" | Ranked channels with reasons |
| FR-3 | "Recommend 5 videos based on my YouTube library" | Reasons; watch history is not used |
| FR-4 | "Analyse my YouTube library and compare with my previous snapshot" | Top channels, categories, durations; snapshot note |
| FR-5 | "Make a 60-minute English playlist on operating systems, no video over 15 minutes" | Proposal only; nothing written yet |
| FR-5 | Reply "Yes, create it" | Playlist link; added and failed counts |
| Safety | Ask for a playlist, then say "maybe" | Nothing is created without a clear yes |

## 2. Product skill end to end (`video-to-playlist`)

Prompt: "Use the video-to-playlist skill on https://www.youtube.com/watch?v=cQP8WApzIQQ with a 45-minute budget." Show each step: seed summary, similar videos, proposal with short analysis, explicit confirmation, created playlist, final summary. Rules: [[playlist-confirmation-and-idempotency]].

## 3. `local-check` live

Ask the client to run the `local-check` skill, or run the steps in a terminal:

```powershell
python -m compileall -q src tests
python -c "import src.server"
python -m pytest -q
python -m pytest tests/test_e2e_mcp.py -q
```

Expected: PASS for build, test, server start, read-only call and report.

## 4. `brain-query` live

Ask the client to use `brain-query` on the vault, for example:

- "Why does Vidora reject a request before calling YouTube when quota is low?" Expected sources: [[quota-concurrency-and-budgeting]], [[youtube-api-quotas]].
- "How does Vidora stop a video title from creating a playlist?" Expected source: [[prompt-injection-defense]].
- "Which ADR decided to rank videos with TF-IDF, and why?" Expected sources: ADR-04, [[cosine-similarity-tfidf]].

## 5. Requirement walk-through: BR-4 / NFR-PERF-2 (quota pre-flight)

| Step | Artefact | What to show |
| :--- | :--- | :--- |
| Requirement | SRS BR-4: "Reject a request before any API call if the quota is not enough." | `docs/Wizards_SRS.pdf` §5.5 |
| Brain note | [[quota-concurrency-and-budgeting]] | Pre-flight checks with a safety reserve; locks so parallel requests cannot spend the same budget |
| ADR | `docs/adr/003-sqlite-persistence-and-quota-ledger.md` | Decision 2: pre-flight and concurrency control; cites the note above |
| Code | `src/quota.py`, `QuotaAndCacheService.reserve_usage` | Under one lock: check cost + safety reserve against the remaining budget, raise `QuotaExceededError`, otherwise record the reservation |
| Call sites | `src/server_discovery.py`, `src/server_library.py`, `src/server_playlist.py` | Every tool calls `reserve_usage` before the provider is used |
| Tests | `tests/test_e2e_mcp.py::test_e2e_quota_rejected_before_any_api_call`, `tests/test_quota.py::test_concurrent_reservations_cannot_spend_the_same_remaining_quota`, `tests/test_security.py::test_quota_exceeded_blocks_before_spend` | Zero API requests when over budget; exactly one of 8 parallel reservations succeeds |
| Trace | `docs/traceability.md`, row "BR-4, NFR-PERF-2, TQ-6" | Links all of the above |

Run the three tests live: `python -m pytest tests/test_e2e_mcp.py::test_e2e_quota_rejected_before_any_api_call tests/test_quota.py::test_concurrent_reservations_cannot_spend_the_same_remaining_quota tests/test_security.py::test_quota_exceeded_blocks_before_spend -v`

## 6. Release tag

After the demo branch is final and CI is green: `git tag -a v1.0.0 -m "Vidora 1.0.0"` then `git push origin v1.0.0`. Changes are listed in `CHANGELOG.md`.

## After the demo

Write the Stage 4 review in this folder (what was shown, questions asked, issues found) and record it in [[log]].

## Related notes

- [[stage-3-review]]
- [[stage-2-review]]
- [[log|Activity Log]]
