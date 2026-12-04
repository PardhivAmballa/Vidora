# Vidora Requirements Traceability Matrix

This is the traceability matrix that SRS Appendix B.3 names `docs/traceability-matrix.md`; it uses the Stage 3 file name. Each row traces a requirement from the [SRS](srs.md) through its brain note, ADR, code, tests, skill and the change that delivered it (SE-5). Test-case IDs (TC-xx) refer to [testing.md](testing.md); defect IDs (D-xx) refer to [defects.md](defects.md).

**Issues and pull requests:** the team tracked work through commits on `main` and one pull request, [PR #1](https://github.com/PardhivAmballa/Vidora/pull/1) (merged as `feb1e07`), which delivered the Stage 3 test suite and feature improvements across most modules. No GitHub Issues were filed during Stages 1–3, so the Issue column lists the defect-log entry where one exists. New work should open an Issue first and reference it in the pull request (SRS §6.3).

## Functional requirements

| Requirement | Brain note | ADR | Code | Tests | Skill | Issue / defect | PR / commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| FR-1 Similar videos | `[[cosine-similarity-tfidf]]`, `[[metadata-tfidf-similarity-and-constraints]]` | ADR-01, ADR-04 | `src/server_discovery.py`, `src/similarity.py`, `src/provider.py` | TC-01–06, TC-47, TC-48, TC-L1, TC-L2, TC-L4 (`test_provider.py`, `test_similarity.py`, `test_server.py`, `test_e2e_mcp.py`, `test_live_api.py`) | `video-to-playlist` | D-01, D-09 | PR #1; `6438922`, `f0834ca`, `4179d04` |
| FR-2 Similar channels | `[[metadata-tfidf-similarity-and-constraints]]` | ADR-02, ADR-04 | `src/server_discovery.py`, `src/provider.py`, `src/similarity.py` | TC-07–10, TC-L3 (`test_provider_extended.py`, `test_server.py`, `test_e2e_mcp.py`) | — (MCP tool `get_similar_channels`) | — | PR #1; `beb40dd` |
| FR-3 Recommendations | `[[oauth2-token-lifecycle]]`, `[[youtube-api-quotas]]` | ADR-02, ADR-03 | `src/server_library.py`, `src/analytics.py`, `src/provider.py` | TC-11–13, TC-46, TC-53, TC-54 (`test_server.py`, `test_analytics.py`, `test_oauth_auth.py`, `test_e2e_mcp.py`) | — (MCP tool `get_recommendations`) | D-01, D-05, D-08, D-11, D-12 | PR #1; `1f249cb`, `f0834ca` |
| FR-4 Library analysis | `[[sqlite-cache-freshness-and-privacy]]` | ADR-03 | `src/server_library.py`, `src/analytics.py` | TC-14–17, TC-49 (`test_analytics.py`, `test_server.py`, `test_e2e_mcp.py`) | — (MCP tool `analyse_library`) | — | PR #1; `1f249cb` |
| FR-5 Constrained playlist | `[[playlist-constraint-algorithm]]`, `[[playlist-confirmation-and-idempotency]]` | ADR-01, ADR-03, ADR-04 | `src/server_playlist.py`, `src/server_state.py`, `src/provider.py` | TC-18–26, TC-45, TC-51, TC-L5 (`test_server.py`, `test_duration_parsing.py`, `test_provider_extended.py`, `test_e2e_mcp.py`) | `video-to-playlist` | D-02, D-07, D-10 | PR #1; `c09263a`, `beb40dd` |

## Skill requirements

| Requirement | Brain note | ADR | Artefact | Tests / evaluation | Issue / defect | PR / commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| SK-1 `video-to-playlist` | `[[playlist-constraint-algorithm]]`, `[[playlist-confirmation-and-idempotency]]` | ADR-04 | `skills/video-to-playlist/SKILL.md` | testing.md §7.2 (tool tests TC-03, TC-18–33; manual skill evaluation) | — | `851bec3`, `c879a0a` |
| SK-2.1 `brain-ingest` | `[[para-knowledge-management]]` | — | `skills/brain/brain-ingest/SKILL.md` | CI frontmatter; testing.md §7.3 | — | `c879a0a` |
| SK-2.2 `brain-refine` | `[[para-knowledge-management]]` | — | `skills/brain/brain-refine/SKILL.md` | CI frontmatter and wikilink check; testing.md §7.3 | D-03 | `c879a0a` |
| SK-2.3 `brain-query` | `[[para-knowledge-management]]` | — | `skills/brain/brain-query/SKILL.md` | CI frontmatter; testing.md §7.3; Stage 4 manual evaluation | — | skills move (2026-12-02) |
| SK-2.4 `local-check` | `[[github-actions-ci-setup]]` | — | `skills/local-check/SKILL.md` | testing.md §7.1 (5/5 PASS) | — | `ed86a5f`, `c879a0a` |
| SK-2.5 Agent Skills format | `[[para-knowledge-management]]` | — | All `skills/**/SKILL.md` files | CI frontmatter check; testing.md §7.3 | — | skills move (2026-12-02) |

## Non-functional requirements and business rules

| Requirement | Brain note | ADR | Code | Tests | Skill | Issue / defect | PR / commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BR-4, NFR-PERF-2, TQ-6 Quota pre-flight | `[[quota-concurrency-and-budgeting]]`, `[[youtube-api-quotas]]` | ADR-03 | `src/quota.py` (`reserve_usage`, `search.list` call bucket, ledger `remaining_budget`) | TC-38, TC-39, TC-40, TC-50–52, TC-L6 (`test_quota.py`, `test_server.py`, `test_e2e_mcp.py`, `test_security.py`) | `local-check` | D-04, D-10 | `86276c1`, PR #1 |
| NFR-PERF-3 Metadata cache | `[[sqlite-cache-freshness-and-privacy]]`, `[[sqlite-fixture-caching]]` | ADR-03 | `src/quota.py` (`get_cached_entry`, `set_cached_entry`) | TC-41 (`test_quota.py`, `test_server.py`) | — | — | `86276c1` |
| NFR-PERF-1 Configurable API timeout | `[[youtube-api-timeouts]]` | ADR-02 | `src/provider.py` (`YOUTUBE_API_TIMEOUT_SECONDS`) | TC-44 (`test_provider_extended.py`) | — | D-06 | 2026-12-04 |
| NFR-SAFE-1, NFR-SAFE-2 Confirmation gate | `[[playlist-confirmation-and-idempotency]]` | ADR-04 | `src/server_playlist.py` | TC-25, TC-27 (`test_server.py`, `test_security.py`) | `video-to-playlist` | — | `beb40dd` |
| NFR-SEC-1, NFR-SEC-3 Minimum OAuth scopes, re-login | `[[oauth2-token-lifecycle]]` | ADR-02 | `src/oauth_auth.py`, `src/provider.py` | TC-12, TC-34, TC-35 (`test_oauth_auth.py`) | — | D-05 | `f0834ca`, D-05 fix (2026-12-02) |
| NFR-SEC-2 No secrets in output | `[[prompt-injection-defense]]` | ADR-02 | `src/provider.py`, `src/demo_runner.py` | TC-36, TC-37; CI secret scan | `local-check` | — | PR #1 |
| NFR-SEC-5 Untrusted metadata | `[[prompt-injection-defense]]` | ADR-04 | `src/server_playlist.py` | TC-33 (`test_server.py`) | `video-to-playlist` | — | `beb40dd` |
| NFR-SEC-6 Single-use, exact-proposal confirmation | `[[playlist-confirmation-and-idempotency]]` | ADR-04 | `src/server_playlist.py`, `src/server_state.py` | TC-28–32 (`test_server.py`) | `video-to-playlist` | — | `beb40dd` |
| TQ-5 Offline CI, separate live tests | `[[github-actions-ci-setup]]` | — | `.github/workflows/ci.yml`, `tests/test_live_api.py` | testing.md §6 | `local-check` | — | `c09263a`, PR #1 |
| TQ-8 Regression test per defect | `[[adr-governance-workflow]]` | — | `docs/defects.md` | D-01–D-15 regression tests | — | D-01–D-16 | 2026-12-04 |

Brain notes are in `brain/resources/`; ADRs are in `docs/adr/`.
