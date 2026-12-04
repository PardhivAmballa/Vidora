# System Architecture and Design Documentation

## 1. System Overview
Vidora acts as a controlled integration layer between an MCP-capable conversational AI client and YouTube's official Data API v3. The architecture isolates external API dependencies behind a provider interface, enforces strict server-side validation and quota pre-flight checks, and maintains an Obsidian Second Brain for knowledge traceability.

---

## 2. System Component Diagram & Responsibilities

The architecture is divided into clear functional boundaries:

[ User ]
│ (Natural Language Intent)
▼
[ MCP Client ] (Claude / Gemini / ChatGPT)
│ (MCP Tool Request / JSON-RPC over stdio)
▼
[ Vidora MCP Server ] (src/server.py)
├── MCP schemas, resources, SDK adapters & dispatch
├── Shared state and formatting (src/server_state.py)
├── Discovery handlers (src/server_discovery.py; FR-1, FR-2)
├── Library handlers (src/server_library.py; FR-3, FR-4)
└── Playlist proposal and confirmation (src/server_playlist.py; FR-5)
│
├──────────────────────────────┐
▼                              ▼
[ YouTube Provider Adapter ]    [ Local Analysis Engine ]
(src/provider.py)             (src/similarity.py)
│                              │
▼                              ▼
[ YouTube Data API v3 ]         [ scikit-learn TF-IDF ]
(External HTTPS API)            (Cosine Similarity Scoring)

### Component Responsibilities:
* **MCP Client:** Conversational interface that collects user intent, renders structured results, and presents a short metadata-grounded analysis of a playlist proposal before requesting explicit confirmation.
* **MCP Entrypoint (`src/server.py`):** Exposes tool/resource schemas, adapts MCP SDK callbacks, dispatches requests to the appropriate handler module, and runs the stdio server.
* **Shared Server State (`src/server_state.py`):** Owns provider/quota services, session-scoped proposal and snapshot state, common errors, and result-formatting helpers.
* **Discovery Handlers (`src/server_discovery.py`):** Validate and execute similar-video and similar-channel discovery (FR-1 and FR-2).
* **Library Handlers (`src/server_library.py`):** Execute recommendations, library analysis, snapshot comparisons, and session data cleanup (FR-3 and FR-4).
* **Playlist Handler (`src/server_playlist.py`):** Applies playlist constraints and enforces the proposal digest, expiry, explicit confirmation, and safe write-result handling (FR-5).
* **YouTube Provider Adapter (`src/provider.py`):** Encapsulates calls to the official YouTube Data API v3, isolates external API mechanics and error handling, and applies the configurable per-request timeout (`YOUTUBE_API_TIMEOUT_SECONDS`, default 30 seconds).
* **Metadata Analysis Engine (`src/similarity.py`):** Computes TF-IDF feature matrices and cosine similarity locally over retrieved metadata.
* **Quota & Cache Service:** Pre-flights API cost estimations against remaining daily budgets and optionally caches responses using SQLite.

---

## 3. API Sequence Diagram (Read and Discovery Flow)

```mermaid
sequenceDiagram
    participant C as MCP Client
    participant S as Vidora MCP Server
    participant D as Discovery Handler
    participant P as YouTube Provider
    participant Y as YouTube Data API v3

    C->>S: call_tool()
    S->>S: validate args and dispatch
    S->>D: get_similar_videos / get_similar_channels
    D->>D: check quota and rank metadata
    D->>P: get/search metadata
    P->>Y: HTTPS GET (v3)
    Y-->>P: JSON response
    P-->>D: normalized metadata
    D->>D: local scoring/rank
    D-->>S: structured result
    S-->>C: TextContent result
```

### Sequence Steps:
1. **Tool Invocation:** The MCP client sends a validated tool request (`call_tool`) with arguments to the Vidora MCP server.
2. **Policy & Quota Gate:** The server validates arguments (`NFR-SEC-5`) and checks quota availability (`NFR-PERF-2`) before issuing external requests.
3. **Provider Execution:** The YouTube provider adapter (`src/provider.py`) executes the official YouTube Data API v3 call over HTTPS and normalizes fields into a consistent dictionary schema.
4. **Local Processing & Response:** The server runs local analysis/ranking or formats the structured result and returns it to the MCP client without leaking credentials or raw API tokens.

---

## 4. Entity-Relationship Diagram (SQLite Quota Ledger & Cache)

```text
+----------------------+    +----------------------+
| quota ledger         |    | metadata cache       |
+----------------------+    +----------------------+
| PK id (INTEGER)      |    | PK cache_key (TEXT)  |
| operation (TEXT)     |    | payload_json (TEXT)  |
| estimated_cost (INT) |    | fetched_at (REAL)    |
| actual_cost (INT)    |    | ttl_seconds (INT)    |
| recorded_at (REAL)   |    +----------------------+
+----------------------+
```

### Schema Notes:
* **Optional Persistence:** SQLite is optional; core server functionality continues operating even when no SQLite database file is configured.
* **Quota Auditability:** Every recorded API operation stores both estimated and actual quota costs alongside a Unix timestamp.
* **Cache Freshness:** Cached entries store retrieval time (`fetched_at`) and TTL (`ttl_seconds`) without storing OAuth secrets or tokens.

---

## 5. State Transition Diagram (Playlist Creation Workflow)

```text
[ Draft ]
│ (valid constraints & pre-flight budget)
▼
[ Validated ] ──(invalid input or quota exceeded)──► [ Rejected ]
│ (candidates selected & proposal built)
▼
[ Proposed / Awaiting Confirmation ]
├──(user cancels or challenge expires)──► [ Cancelled / Expired ] (no write)
├──(proposal modified / invalid replay)──► [ Rejected ] (requires new proposal)
└──(explicit user confirmation + valid server gate)
│
▼
[ Creating Playlist ] ──(API failure / uncertain outcome)──► [ Failed / Uncertain ]
│ (playlist created)
▼
[ Inserting Items ] ──(all inserted)──► [ Completed ]
──(partial / uncertain)──► [ Partially Completed / Uncertain ]
```

### State & Guard Highlights:
* **Mandatory Confirmation Gate:** Playlist creation requires explicit user confirmation bound to the exact proposal and verified server-side.
* **Short Proposal Analysis:** Before confirmation, the client briefly explains topic fit and constraint outcomes using only available video metadata; this analysis does not modify the proposal.
* **No Silent Mutation:** Any change to the proposed items or constraints invalidates prior confirmation.
* **Safe Reconciliation:** Partial item insertions and uncertain API outcomes are reported explicitly without falsely claiming complete success.
---

## 6. UML Use-Case Diagram

Actors are the learner (through an MCP client), the YouTube account holder who grants OAuth access and confirms writes, and the external YouTube Data API v3. Mermaid has no native use-case notation, so use cases are drawn as rounded nodes inside the system boundary.

```mermaid
flowchart LR
    learner(["👤 Learner<br/>(via MCP client)"])
    holder(["👤 YouTube account holder"])
    yt(["🌐 YouTube Data API v3"])

    subgraph Vidora["Vidora MCP Server (system boundary)"]
        UC1(["UC-1 Find similar videos<br/>FR-1"])
        UC2(["UC-2 Find similar channels<br/>FR-2"])
        UC3(["UC-3 Get recommendations<br/>FR-3"])
        UC4(["UC-4 Analyse library<br/>FR-4"])
        UC5(["UC-5 Propose playlist<br/>FR-5"])
        UC6(["UC-6 Confirm and create playlist<br/>FR-5"])
        UC7(["UC-7 Delete session data"])
        UC8(["UC-8 Check quota status"])
        UCA(["Authorize with OAuth<br/>(include)"])
        UCQ(["Pre-flight quota check<br/>(include)"])
    end

    learner --- UC1 & UC2 & UC3 & UC4 & UC5 & UC7 & UC8
    holder --- UC6
    UC3 -. include .-> UCA
    UC4 -. include .-> UCA
    UC6 -. include .-> UCA
    UC1 -. include .-> UCQ
    UC2 -. include .-> UCQ
    UC3 -. include .-> UCQ
    UC4 -. include .-> UCQ
    UC5 -. include .-> UCQ
    UC6 -. include .-> UCQ
    UC6 -. requires .-> UC5
    UCQ --- yt
    UCA --- yt
```

| Use case | Primary actor | Tool / resource | Precondition |
| :--- | :--- | :--- | :--- |
| UC-1 | Learner | `get_similar_videos` | API key configured |
| UC-2 | Learner | `get_similar_channels` | API key configured |
| UC-3 | Learner | `get_recommendations` | Read-only OAuth token |
| UC-4 | Learner | `analyse_library` | Read-only OAuth token |
| UC-5 | Learner | `create_constrained_playlist` (propose) | OAuth token; nothing is written |
| UC-6 | Account holder | `create_constrained_playlist` (`proposal_id` + `confirmed=true`) | Write-scope token, unexpired single-use proposal from the same MCP session, YouTube channel |
| UC-7 | Learner | `delete_user_data` | None |
| UC-8 | Learner | `vidora://quota/status` resource | None |

---

## 7. UML Class Diagram

Vidora's server is organised as Python modules around two service classes. Modules are shown as `<<module>>` classes listing their public functions; module-level state in `src/server_state.py` is shown as attributes.

```mermaid
classDiagram
    direction LR

    class BaseYouTubeProvider {
        <<abstract>>
        +extract_video_id(video_id_or_url) str
        +get_video_metadata(video_id_or_url) dict
        +search_candidate_videos(query, max_results) list
        +get_channel_metadata(channel_identifier) dict
        +resolve_channel_identifier(channel_identifier) dict
        +validate_channel_identifier(channel_identifier) str
        +search_candidate_channels(query, max_results) list
        +check_authorization(write) None
        +get_user_liked_videos() list
        +get_user_subscriptions() list
        +get_user_playlists(include_videos) list
        +create_playlist_and_add_videos(...) dict
        +verify_playlist_contents(playlist_id) list
    }

    class YouTubeDataAPIV3Provider {
        -public API-key client
        -OAuth user client
        +check_authorization(write) None
        +create_playlist_and_add_videos(...) dict
    }

    class YouTubeProviderError {
        +code: str
        +message: str
    }

    class QuotaAndCacheService {
        +daily_limit: int
        +safety_reserve: int
        +search_calls_per_day: int
        +db_path: str
        -_lock: Lock
        -_used_quota: int
        -_search_calls_used: int
        +remaining_quota() int
        +available_for_workflow() int
        +preflight_check(estimated_cost) bool
        +remaining_search_calls() int
        +reserve_usage(operation, estimated_cost, search_calls) int
        +record_usage(operation, estimated_cost, actual_cost) int
        +release_usage(operation, amount, search_calls) int
        +get_cached_entry(cache_key) str
        +set_cached_entry(cache_key, payload_json, ttl_seconds) None
        +get_status() dict
        +close() None
    }

    class QuotaExceededError {
        +estimated_cost: int
        +remaining_quota: int
        +remaining_search_calls: int
    }

    class server_state {
        <<module>>
        +PROPOSAL_TTL_SECONDS = 900
        -_provider: BaseYouTubeProvider
        -_quota_service: QuotaAndCacheService
        -_pending_proposals: dict
        -_library_snapshots: list
        +configure_services(provider, quota_service) None
    }

    class server {
        <<module>>
        +handle_list_tools() list
        +handle_list_resources() list
        +handle_read_resource(uri) str
        +handle_call_tool(name, arguments) list
        +build_server() Server
        +main() None
    }

    class server_discovery {
        <<module>>
        +handle_tool(name, arguments) list
    }
    class server_library {
        <<module>>
        +handle_tool(name, arguments, requester) list
    }
    class server_playlist {
        <<module>>
        +handle_tool(name, arguments, requester) list
    }

    class similarity {
        <<module>>
        +build_metadata_text(record) str
        +rank_by_metadata_similarity(source_item, candidates, top_k) list
    }

    class analytics {
        <<module>>
        +build_user_interest_profile(...) dict
        +recommend_videos(...) list
        +analyze_user_engagement(...) dict
    }

    class oauth_auth {
        <<module>>
        +load_saved_credentials(token_path) Credentials
        +refresh_credentials(credentials) Credentials
        +run_local_oauth_flow(write) Credentials
        +main(argv) int
    }

    BaseYouTubeProvider <|-- YouTubeDataAPIV3Provider
    YouTubeDataAPIV3Provider ..> YouTubeProviderError : raises
    YouTubeDataAPIV3Provider ..> oauth_auth : loads credentials
    QuotaAndCacheService ..> QuotaExceededError : raises
    server_state o-- BaseYouTubeProvider
    server_state o-- QuotaAndCacheService
    server ..> server_discovery : dispatch FR-1, FR-2
    server ..> server_library : dispatch FR-3, FR-4
    server ..> server_playlist : dispatch FR-5
    server_discovery ..> server_state
    server_library ..> server_state
    server_playlist ..> server_state
    server_discovery ..> similarity
    server_library ..> analytics
    analytics ..> similarity
```

The `BaseYouTubeProvider` abstraction (ADR-02) lets every test swap in a fake provider, which is how the offline suite and the end-to-end MCP tests run without the live API.

---

## 8. ER Diagram (Mermaid notation)

The same SQLite schema as Section 4, in standard ER notation. The two tables are independent: the ledger is append-only quota history, and the cache is keyed by request.

```mermaid
erDiagram
    QUOTA_LEDGER {
        INTEGER id PK
        TEXT operation
        INTEGER estimated_cost
        INTEGER actual_cost
        REAL recorded_at
        INTEGER search_calls
        INTEGER remaining_budget
    }
    METADATA_CACHE {
        TEXT cache_key PK
        TEXT payload_json
        REAL fetched_at
        INTEGER ttl_seconds
    }
```
