# Vidora Requirements Traceability Matrix

| Requirement | Component / Module | ADR | Skill | Test Suite | Brain Note |
| :--- | :--- | :--- | :--- | :--- | :--- |
| FR-1 | `src/similarity.py`, `src/server.py` | ADR-01, ADR-04 | `video-to-playlist` | `tests/test_similarity.py`, `tests/test_server.py` | `[[cosine-similarity-tfidf]]` |
| FR-2 | `src/provider.py`, `src/similarity.py` | ADR-02, ADR-04 | `brain-query` | `tests/test_provider.py`, `tests/test_similarity.py` | `[[metadata-tfidf-similarity-and-constraints]]` |
| FR-3 | `src/provider.py`, `src/quota.py` | ADR-02, ADR-03 | `brain-query` | `tests/test_quota.py`, `tests/test_server.py` | `[[youtube-api-quotas]]` |
| FR-4 | `src/quota.py`, `src/similarity.py` | ADR-03, ADR-04 | `brain-query` | `tests/test_quota.py`, `tests/test_similarity.py` | `[[sqlite-cache-freshness-and-privacy]]` |
| FR-5 | `src/server.py`, `src/quota.py` | ADR-01, ADR-03, ADR-04 | `video-to-playlist` | `tests/test_server.py`, `tests/test_security.py` | `[[playlist-confirmation-and-idempotency]]` |
| NFR-PERF-2 | `src/quota.py` | ADR-03 | `local-check` | `tests/test_quota.py` | `[[quota-concurrency-and-budgeting]]` |
| NFR-SEC-1 / SEC-2 | `src/server.py`, `src/provider.py` | ADR-01, ADR-02 | `local-check` | `tests/test_security.py` | `[[prompt-injection-defense]]` |
